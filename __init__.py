"""Optional ComfyUI custom-node entry point; the engine also runs standalone."""
from .freevideo_engine.comfy_logging import configure_managed_logging
from .freevideo_engine.comfy_privacy import configure_managed_privacy

configure_managed_logging()
configure_managed_privacy()

WEB_DIRECTORY = './web'


async def comfy_entrypoint():
    from .freevideo_engine.comfy_environment import control_process
    from .freevideo_engine.gpu_pool import pool_enabled
    if control_process() and pool_enabled():
        from server import PromptServer
        from .freevideo_engine import comfy_bridge
        from .freevideo_engine.comfy_pool import register_pool
        await register_pool(PromptServer.instance, root=comfy_bridge.installation_root(),
                            source=comfy_bridge.source_root())
    from .freevideo_engine.comfy_progress import register as progress_routes
    progress_routes()
    try:
        from .freevideo_engine.comfy_chain import register as chain_routes
        chain_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Chain routes not registered: %s', error)
    from .freevideo_engine.comfy_upload import register
    register()
    from .freevideo_engine.comfy_setup import register as setup_routes
    setup_routes()
    from .freevideo_engine.prompt_vlm.service import register as prompt_routes
    prompt_routes()
    try:
        from .freevideo_engine.image_gen.service import register as image_routes
        image_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Image generation routes not registered: %s', error)
    try:
        from .freevideo_engine.dubbing.service import register as dubbing_routes
        dubbing_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Dubbing routes not registered: %s', error)
    try:
        # Eclipse's opening screen from the page's first frame (no ComfyUI loading screen first).
        from .freevideo_engine.comfy_boot import register as boot_screen
        boot_screen()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Opening screen not registered: %s', error)
    try:
        # The page's files once, compressed, then checked again instead of downloaded again on every visit.
        from .freevideo_engine.web_cache import register as page_cache
        page_cache()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Page file caching not registered: %s', error)
    from .freevideo_engine.comfy_launcher_api import register as launcher_routes
    launcher_routes()
    try:
        # Lets a script or helper on this computer stop Eclipse like Ctrl+C, without killing the process.
        from .freevideo_engine.comfy_quit import register as quit_route
        quit_route()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Shut-down route not registered: %s', error)
    from .freevideo_engine.comfy_updates import register as update_routes
    update_routes()
    from .freevideo_engine.comfy_library import register as library_routes
    library_routes()
    from .freevideo_engine.comfy_editor import register as editor_routes
    editor_routes()
    from .freevideo_engine.editor_export import register as editor_export_routes
    editor_export_routes()
    from .freevideo_engine.comfy_capabilities import register as capabilities_routes
    capabilities_routes()
    from .freevideo_engine.comfy_monitor import register as monitor_routes
    monitor_routes()
    from .freevideo_engine.subtitle_ears import register as subtitle_ears_routes
    subtitle_ears_routes()
    from .freevideo_engine.editor_music import register as editor_music_routes
    editor_music_routes()
    from .freevideo_engine.subtitle_files import register as subtitle_file_routes
    subtitle_file_routes()
    from .freevideo_engine.comfy_share import register as share_routes
    share_routes()
    from .freevideo_engine.swap_lora import register as swap_lora_routes
    swap_lora_routes()
    from .freevideo_engine.fast_pack import register as fast_pack_routes
    fast_pack_routes()
    from .freevideo_engine.comfy_metadata import register as workflow_backfill
    workflow_backfill()
    try:
        from .freevideo_engine.agent.routes import register as agent_routes
        agent_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Agent routes not registered: %s', error)
    try:
        # LoRA Studio: training sets, H3 LoRA training and @Name LoRAs (fork addition).
        from .freevideo_engine.lora_studio.routes import register as lora_studio_routes
        lora_studio_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] LoRA Studio routes not registered: %s', error)
    try:
        # Sound Studio: sound effects from words and the sound library (fork addition).
        from .freevideo_engine.sound_studio import register as sound_studio_routes
        sound_studio_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Sound Studio routes not registered: %s', error)
    try:
        # Sound Studio "Match a video": sound effects timed to a clip (HunyuanVideo-Foley, set up on request).
        from .freevideo_engine.foley import register as foley_routes
        foley_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Match a video routes not registered: %s', error)
    try:
        # 18+ content: the Settings switch (off by default), its add-ons and its adults-only rule (fork addition).
        from .freevideo_engine.adult import register as adult_routes
        adult_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] 18+ routes not registered: %s', error)
    try:
        # Film switches that used to be start-up variables, now in Settings (fork addition).
        from .freevideo_engine.switches import register as switch_routes
        switch_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Film switch routes not registered: %s', error)
    try:
        # Trial: the local prompt model rewrites a pasted film's action lines (fork addition; off by default).
        from .freevideo_engine.film_enhance import register as film_enhance_routes
        film_enhance_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Film enhance route not registered: %s', error)
    try:
        # The phone review page: each film's shots, their checks, keep or film again (fork addition).
        from .freevideo_engine.review_page import register as review_page_routes
        review_page_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Review page not registered: %s', error)
    try:
        # Take Report Card: checks every finished take (fork addition).
        from .freevideo_engine.report_card import register as report_card_routes
        report_card_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Report Card routes not registered: %s', error)
    try:
        # Ensemble shot: two or more cast characters with their faces held (fork addition).
        from .freevideo_engine.ensemble import register as ensemble_routes
        ensemble_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Ensemble shot routes not registered: %s', error)
    try:
        # Brand finisher: end card, logo, look and mixed sound on a take (fork addition).
        from .freevideo_engine.finish import register as finish_routes
        finish_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Brand finisher routes not registered: %s', error)
    try:
        # Running checks, finishes, exports, ensemble shots and LoRA training in the top bar's Tasks (fork addition).
        from .freevideo_engine.activity import register as activity_routes
        activity_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Activity routes not registered: %s', error)
    try:
        # Remake this take: a saved video queued again from the graph it carries (fork addition).
        from .freevideo_engine.remake import register as remake_routes
        remake_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Remake routes not registered: %s', error)
    try:
        # Effects on a finished take: clean-up passes on LTX 2.5 IC-LoRAs (fork addition).
        from .freevideo_engine.effects import register as effects_routes
        effects_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Effects routes not registered: %s', error)
    try:
        # Face detail: each cast face of a finished take filmed again up close with its LoRA and put back (fork addition).
        from .freevideo_engine.face_detail import register as face_detail_routes
        face_detail_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Face detail routes not registered: %s', error)
    try:
        # Review notes: notes pinned to a time on a take that become a retake (fork addition).
        from .freevideo_engine.review_notes import register as review_notes_routes
        review_notes_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Review notes routes not registered: %s', error)
    try:
        # Camera path presets: a guide clip from the opening picture used as depth (fork addition).
        from .freevideo_engine.camera_paths import register as camera_routes
        camera_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Camera path routes not registered: %s', error)
    try:
        # Prompt checker: what the video model often gets wrong in a prompt (fork addition).
        from .freevideo_engine.prompt_check import register as prompt_check_routes
        prompt_check_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Prompt checker routes not registered: %s', error)
    try:
        # Tracked graphics: a logo or screen recording pinned to a surface in a take (fork addition).
        from .freevideo_engine.tracked_graphics import register as tracked_routes
        tracked_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Tracked graphics routes not registered: %s', error)
    try:
        # Storyboard for pasted films: cast photos for the picture model and approved pictures for the film.
        from .freevideo_engine.storyboard import register as storyboard_routes
        storyboard_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Storyboard routes not registered: %s', error)
    try:
        # Export pack: 9:16, 4:5, 1:1 and 16:9 framed on the faces, sound at -14 LUFS (fork addition).
        from .freevideo_engine.export_pack import register as export_pack_routes
        export_pack_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Export pack routes not registered: %s', error)
    try:
        # Phone notices and daily backups (fork addition, roadmap item 13).
        from .freevideo_engine.keeping import register as keeping_routes
        keeping_routes()
    except Exception as error:
        import logging
        logging.warning('[Eclipse] Notices and backups not registered: %s', error)
    from .freevideo_engine.comfy_nodes import FreeVideoExtension, register_prompt_cleanup
    register_prompt_cleanup()
    from .freevideo_engine.comfy_nodes import schedule_startup_prefetch
    schedule_startup_prefetch()
    return FreeVideoExtension()
