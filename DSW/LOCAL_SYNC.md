# 本地 ↔ DSW 同步规范（LOCAL_SYNC）

> 2026-12-16 定稿：**本地 Windows 流水线是最新、最正确的唯一版本**。
> - `app/tools/` = 本地 `E:\AI\pipelines\autovideo\tools` 的逐字节镜像（54 个文件，md5 一致；每次本地更新后提交到 git）。
> - `DSW/tools/` = DSW 服务器侧独有工具，单独成模块；不得与 app/tools 混放。
>
> **DSW 更新流程**：
> 1. `cd /mnt/workspace && git clone https://github.com/gyl1041/video-pipelines.git av`（已有则 `git pull`）。
> 2. DSW 只用 `app/tools/`（与本地一致的最新脚本）+ `DSW/tools/`（DSW 独有：pro_* / cinema-v2 / edit / seedance_prompt 等云端流程）。
> 3. 禁止 DSW 直接改 `app/tools/` 并提交；如需改，开 issue/PR 或写进 `DSW/tools/` 或提交补丁给本地合并。
> 4. 每次 pull 后校验 md5 与本文件清单一致。
> 5. 本地改动后如影响 DSW，同步更新 `DSW/*.md` 与本文件。
>
> 门禁：本地 `pro_local.py --stage all` 末段自动跑 `regression_gate.py`（不变量台账 `notes/pipeline-invariants.md`），FAIL 退出码 1 拒出片。

## app/tools 清单（size / md5 前10位）

| 文件 | bytes | md5 |
|---|---|---|
| _gen_prop4.py | 1031 | 68bb605e43 |
| _indextts_payload.json | 395 | f7aa3bfb53 |
| _indextts_worker.py | 2079 | 42c0ce24b2 |
| _port_to_repo.py | 6516 | f1f6e433df |
| adapt_check.py | 8434 | 46cc3b5db3 |
| align_srt.py | 6154 | 7346b4a9ee |
| asr_words.py | 1316 | aabefd81c3 |
| asset_bible.py | 9570 | e2dcdb56bc |
| audio_design.py | 20150 | 72a497e1b1 |
| blockout.py | 12702 | 5e425b09b2 |
| camera_moves.py | 26012 | 8b91ce58ce |
| cleanup.py | 2062 | e6a4a49c10 |
| cleanup_disk.py | 7333 | 42b8a27fe0 |
| conform.py | 3667 | 6efcec9f29 |
| director_enrich.py | 33103 | f8eb6be32d |
| director_review.py | 10823 | f86373d653 |
| drama_anime.py | 13589 | 541cd18952 |
| drama_edit.py | 11173 | e343e3fcd0 |
| drama_qc.py | 6498 | b5327b5146 |
| drama_tts.py | 8108 | ffb576cf5d |
| face_gfpgan.py | 7961 | ab256cb1df |
| face_restore.py | 21290 | c89a5c3abe |
| face_still.py | 6247 | 494e40c02a |
| i2v_gen.py | 14730 | 359d4eb8a4 |
| i2v_wan22_batch.py | 6428 | b6a4adf3ea |
| import_illustrated.py | 2707 | 3ffbe5ea73 |
| lipsync.py | 18250 | 75c69cc3f2 |
| llm_router.py | 3021 | a0c85e980f |
| make_charrefs.py | 3908 | c31cc09851 |
| make_keyframes.py | 15868 | a5af50f870 |
| make_video.py | 15083 | de193e3d83 |
| models.json | 15398 | dec6f56982 |
| novel_close.py | 2239 | 9f6d881582 |
| preview_compare.py | 2848 | 7a529c3177 |
| preview_sample.py | 2159 | 5789fa0bbd |
| pro_local.py | 55566 | a3d15e759f |
| prompt_builder.py | 16378 | f417a3fa44 |
| prompt_templates.json | 6488 | dea05c5af4 |
| qc.py | 3622 | 7ca152e2f1 |
| qc_auto.py | 10915 | be049e1632 |
| regression_gate.py | 15606 | 61074d501f |
| scene_plates.py | 5189 | 8224e43ee0 |
| sd_charref.py | 7021 | c62a67f586 |
| sd_gen.py | 19774 | c1f362a5a5 |
| sfx_mix.py | 22503 | 7e380fed98 |
| short_drama.py | 16550 | ca7763ed85 |
| short_split.py | 5811 | 2575e6ab70 |
| tts_block.py | 16765 | 759836de5a |
| tts_indextts.py | 10995 | 8c047da94f |
| tts_multi.py | 8032 | af01a29971 |
| upscale.py | 12168 | e73a65adc9 |
| voice_compare.py | 4266 | c762b56906 |
| voice_sample.py | 2179 | b17c4198c8 |
| 清理磁盘.bat | 709 | 7adc2a5521 |

## DSW/tools 清单（size）

| 文件 | bytes |
|---|---|
| asset_route.py | 3004 |
| blockout_gen.py | 10414 |
| check_cast.py | 11922 |
| check_motion.py | 4639 |
| check_scene_consistency.py | 9029 |
| cinema_prep.py | 19849 |
| cinema_stills.py | 52923 |
| drama_comfy.py | 14601 |
| drama_i2v.py | 12740 |
| drama_metrics.py | 4703 |
| dynamic_comic.py | 10579 |
| edit.py | 22811 |
| make_depth.py | 2276 |
| make_pose.py | 4519 |
| normalize_clips.py | 4734 |
| paths.py | 4512 |
| pro_audio.py | 47284 |
| pro_canvas.py | 9804 |
| pro_qc.py | 23789 |
| pro_script.py | 22064 |
| pro_template.py | 27964 |
| seedance_prompt.py | 17990 |
| train_lora.sh | 3570 |
