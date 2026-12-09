"""LoRA files for MOSS-Image (ComfyUI-native, keys `diffusion_model.layers.N.proj.<q|k|v|o|ffn_up_gate|ffn_down>.lora_A/B`).

The branch is added by a forward hook on each target Linear, so it works the same whether the DiT is resident or its
layers are streamed from disk (the streamed modules keep their identity; only their weights are swapped)."""
import json
import re

_KEY = re.compile(r'^(?:diffusion_model\.|transformer\.)?(layers\.\d+\.proj\.\w+)\.lora_(A|B)\.weight$')


def _groups(keys):
    groups = {}
    for key in keys:
        found = _KEY.match(key)
        if found:
            groups.setdefault(found.group(1), {})[found.group(2)] = key
    return groups


def _alpha_over_rank(metadata):
    try:
        adapter = json.loads((metadata or {}).get('lora_adapter_metadata') or '{}')
        return float(adapter['lora_alpha']) / float(adapter['r'])
    except (ValueError, KeyError, TypeError, ZeroDivisionError):
        return 1.0


def inspect_file(path):
    """Header-only check: ``dict(ok, reason)`` like qwen_lora.inspect_file."""
    from safetensors import safe_open
    try:
        with safe_open(str(path), framework='pt', device='cpu') as handle:
            keys = list(handle.keys())
            if not keys:
                return dict(ok=False, reason='empty')
            groups = _groups(keys)
            if not groups or not all(set(g) == {'A', 'B'} for g in groups.values()):
                return dict(ok=False, reason='other-model')
            for group in groups.values():
                a, b = (tuple(handle.get_slice(group[s]).get_shape()) for s in 'AB')
                if len(a) != 2 or len(b) != 2 or a[0] != b[1] or a[0] < 1:
                    return dict(ok=False, reason='shape')
            return dict(ok=True, reason=None)
    except Exception:
        return dict(ok=False, reason='unreadable')


def read(path, strength=1.0):
    """-> {module path: (a [r, in], b [out, r], scale)} on the CPU in bf16."""
    import torch
    from safetensors import safe_open
    with safe_open(str(path), framework='pt', device='cpu') as handle:
        scale = float(strength) * _alpha_over_rank(handle.metadata())
        return {name: (handle.get_tensor(g['A']).to(torch.bfloat16), handle.get_tensor(g['B']).to(torch.bfloat16), scale)
                for name, g in _groups(handle.keys()).items()}


def attach(transformer, loras, device):
    """Hooks the ``[{'path', 'strength'}]`` LoRAs onto ``transformer``; returns the hook handles (remove them after)."""
    modules = dict(transformer.named_modules())
    branches = {}
    for item in loras:
        for name, (a, b, scale) in read(item['path'], item.get('strength', 1.0)).items():
            module = modules.get(name)
            if module is None or a.shape[1] != module.in_features or b.shape[0] != module.out_features:
                raise ValueError('invalid_lora_model')
            branches.setdefault(name, []).append((a.to(device), b.to(device), scale))
    handles = []
    for name, rows in branches.items():
        def hook(module, inputs, output, rows=rows):
            x = inputs[0]
            for a, b, scale in rows:
                output = output + (x.to(a.dtype) @ a.T @ b.T * scale).to(output.dtype)
            return output
        handles.append(modules[name].register_forward_hook(hook))
    return handles
