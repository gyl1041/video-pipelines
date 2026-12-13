# 给 Claude Code 的部署任务书（复制整段发给它）

> 用法：在 `/mnt/workspace/av` 目录下执行 `claude`，然后把下面 **【任务书】** 整段粘贴进去。
> 分段发效果更好（一次一件事，避免它一口气乱跑）。

---

## 【任务书 · 第 1 段】读文档 + 出计划（不要执行）

```
你是部署工程师。目标：在这台阿里云 PAI-DSW（A10 24G，Ubuntu 22.04，无 sudo）上，
把当前目录的视频流水线装好，最终能跑通一集 30 秒短剧。

现在只做一件事：
1. 读 deploy/DSW.md、deploy/install_dsw.sh、deploy/env.example、deploy/models.manifest
2. 检查当前环境：nvidia-smi、python3 -V、df -h /mnt/workspace、command -v ffmpeg node npm git
3. 给我一份"你要执行的命令清单 + 预计耗时 + 每步风险"，按顺序编号
4. 列出你认为可能失败的点，以及对应备选方案

要求：这一步不要执行任何安装命令，只输出计划，等我确认。
```

## 【任务书 · 第 2 段】执行安装

```
计划我确认了，开始执行。

约束：
- 不要用 sudo，不要 apt-get（DSW 容器没权限）
- 不要删除任何已有文件
- 每完成一步，输出：做了什么、是否成功、关键日志 3 行
- 某一步失败：先给诊断（错误原文 + 原因），给 2 个修法，等我选，不要自己乱试

执行顺序：
1. bash deploy/install_dsw.sh
2. /mnt/workspace/venvs/av/bin/python deploy/check_env.py
   把 FAIL 项逐条列出来
```

## 【任务书 · 第 3 段】修到自检全绿

```
按 check_env.py 的 FAIL 逐项修。修一个验证一个，修完再下一个。
允许的操作：pip 安装、软链、改 .env、下载静态二进制到 /mnt/workspace/bin
不允许：sudo、apt、rm -rf
全绿后把最终 check_env 输出贴给我。
```

## 【任务书 · 第 4 段】下模型

```
按 deploy/models.manifest 下模型，先只下 core 组：
  /mnt/workspace/venvs/av/bin/python deploy/fetch_models.py --group core --root /mnt/workspace/models

下完做三件事：
1. 用 ls -lh 列出每个模型文件的实际大小，和 manifest 里的预期对比，标出不一致的
2. 生成 ComfyUI/extra_model_paths.yaml（内容见 deploy/DSW.md 第 2 节）
3. 报告总占用磁盘
```

## 【任务书 · 第 5 段】起 ComfyUI 并验收

```
起 ComfyUI：
  nohup /mnt/workspace/venvs/av/bin/python /mnt/workspace/ComfyUI/ComfyUI/main.py \
        --listen 127.0.0.1 --port 8188 > /mnt/workspace/logs/comfy.log 2>&1 &
然后：
1. 轮询 curl -s http://127.0.0.1:8188/system_stats 直到有 JSON 返回（最多等 120 秒）
2. 失败就读 /mnt/workspace/logs/comfy.log 最后 30 行，给诊断
3. 成功后报告：ComfyUI 版本、显存、已加载的自定义节点列表
```

## 【任务书 · 第 6 段】跑通一镜（最省钱的验证）

```
用工具目录里已有的示例 shots.json（没有就告诉我，我给你路径），只跑第 1 镜的静帧：
  cd /mnt/workspace/av && source .env
  /mnt/workspace/venvs/av/bin/python tools/short_drama.py <shots.json> --stage stills --only 1

然后把生成的图片绝对路径给我，并说明用了多少时间和显存峰值。
```

## 【任务书 · 第 7 段】全流程一集

```
静帧我确认了，跑完整一集：
  /mnt/workspace/venvs/av/bin/python tools/short_drama.py <shots.json> --stage all --keep-servers

要求：
- 每完成一个 stage 报一次进度（stage 名 + 耗时）
- 口型阶段开始前先 pkill -f ComfyUI（24G 不够两个模型同时驻留），跑完再重新起
- 结束给我：成片绝对路径、时长、分辨率、文件大小、QC 结果
```

## 【任务书 · 收尾】

```
总结这次部署：
1. 列出你改动/创建的所有文件
2. 给出"下次开机最快恢复"的命令清单（含启动 ComfyUI、起 Claude）
3. 提醒我保存镜像 + 停止实例
```

---

# 你需要注意的三件事

1. **Claude 要执行 bash 时会问权限**，看到是 `deploy/` 或 `python tools/` 的命令就批准；看到 `rm -rf`、`sudo`、`curl | bash` 要拦下来问它为什么。
2. **模型下载最容易被卡**（40G）。如果 ModelScope 慢或报错，让它改用 `HF_ENDPOINT=https://hf-mirror.com huggingface-cli download ...`。
3. **不要让它在同一轮里干太多**。Claude 的上下文会被长日志吃掉；一段干完、看到结果，再发下一段。
