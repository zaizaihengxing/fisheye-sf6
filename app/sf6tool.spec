# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['sf6tool.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=['websocket_client', 'ctypes'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['lang', 'contrib_lib', '_build_report', '_build_sf6db', '_calib_dr', '_check_atemi', '_check_report', '_demo_walk_hit', '_dr_from_capture', '_dump_actions', '_dump_rects', '_feed_replays', '_gather_report', '_index_refs', '_matrix', '_measure_dr', '_mine', '_patch_timer', '_probe_actions', '_probe_atemi', '_probe_framemeter', '_probe_replay', '_probe_sagauge', '_scan_fields', 'advice', 'align_raw', 'align_replay_pos', 'analyze_bridge', 'archive_captures', 'attribute_matches', 'attribute_rounds', 'auto_label', 'backfill_en', 'batch_report', 'boxdb', 'bridge_common', 'ca_check', 'ca_only', 'calc_wave_dist', 'capture_reach', 'combo_library', 'conclusion_lib', 'conflict_report', 'counter_lib', 'diff_report', 'drcalc_lib', 'drcalib_lib', 'farm2', 'fetch_github_fat', 'frame_at', 'frame_diff', 'framemodel_lib', 'habit_lib', 'habit_options', 'habit_stats', 'harvest_dist', 'hp_lib', 'id_by_duration', 'input_attribution', 'kpi_lib', 'label_system', 'labels', 'learn_lib', 'libdata_lib', 'make_synth', 'matchup', 'md2word', 'matchup_stats', 'measure_reach', 'mine_all', 'mixup_lib', 'move_lookup', 'move_resolver', 'native_hits_lib', 'neutral', 'option_denial', 'option_lib', 'prescription_lib', 'punish_calc', 'punish_events', 'punish_grade', 'punish_grade2', 'punish_grade3', 'punish_list', 'punish_sheet', 'punish_sheet2', 'punish_window', 'reach', 'react_lib', 'replay_input_stats', 'report_bridge', 'review_all', 'review_one', 'round_flow', 'routes', 'screenshot', 'sf6_analyze', 'sf6_common', 'sf6_fat', 'sf6_punish_check', 'sf6_report5', 'sf6_review', 'sf6_state', 'sf6_trend', 'sf6db', 'starter_todo', 'status_check', 'sweep_fat', 'sweep_from_fat', 'sweep_full', 'timeline_lib', 'universal_ids', 'validate_params', 'video_manifest', 'yunao', 'yuyan', 'zh_names'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='sf6tool',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
