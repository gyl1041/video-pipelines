# -*- coding: utf-8 -*-
"""run_novel_pipeline.py — shuohao-skills 上游(大纲/角色/美术/剧本/站位/分镜) 串联 + 接入 h3drama。

确定性部分：
  1) 按约定目录发现 <demo>/{outline,characters,art,script,staging,storyboard} 里的产物
  2) 依次跑每个 skill 的 validate（门禁）——**不过门自动重写该阶段 JSON 并重跑，最多 --retries 次**（--no-auto-fix 关闭）
  3) 跑 novel-storyboard 的 18 道门
  4) 调 storyboard_bridge.py → shots_spec_bridge.json / assets_spec_bridge.json
  5) 调 spec_gate.py（h3drama 硬门禁）——同样支持 auto-fix 重写 shots_spec
  6) 汇总打印，写 <demo>/pipeline_report.json

自动修复（auto-fix）走本地 LiteLLM（默认 http://127.0.0.1:4000/v1，model=pipe-brain）；
可用环境变量 LITELLM_URL / LITELLM_KEY / FIX_MODEL 改。重写仍失败才停（exit 1）。

用法：
  python run_novel_pipeline.py --demo E:\\AI\\projects\\h3drama\\<剧> --name <剧名> --eps 1-3 --aspect 9:16
  python run_novel_pipeline.py --demo <dir> --stage seed     # 只生成各阶段 seed 骨架
  python run_novel_pipeline.py --demo <dir> --stage validate # 只 validate
  python run_novel_pipeline.py --demo <dir> --stage bridge   # 只 bridge + spec_gate
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
LITELLM_URL = os.environ.get("LITELLM_URL", "http://127.0.0.1:4000/v1/chat/completions")
LITELLM_KEY = os.environ.get("LITELLM_KEY", "sk-local-4000")
FIX_MODEL = os.environ.get("FIX_MODEL", "pipe-brain")


def find_skills_dir(explicit=None):
    cands = []
    if explicit:
        cands.append(explicit)
    if os.environ.get("SHUOHAO_SKILLS"):
        cands.append(os.environ["SHUOHAO_SKILLS"])
    repo = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))  # repo/app/tools/h3drama -> repo
    cands += [
        os.path.join(repo, "skills", "shuohao"),
        r"E:\AI\pipelines\shuohao-skills\skills",
        os.path.join(HERE, "skills", "shuohao"),
    ]
    for c in cands:
        if c and os.path.isdir(os.path.join(c, "novel-storyboard")):
            return c
    raise SystemExit("找不到 shuohao skills 目录（用 --skills-dir 或 SHUOHAO_SKILLS 指定）")


def _node():
    return os.environ.get("NODE_EXE") or "node"


def run(cmd, label, capture=True):
    print("\n$ " + " ".join('"%s"' % c if " " in str(c) else str(c) for c in cmd), flush=True)
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    if p.returncode != 0:
        tail = "\n".join(out.strip().splitlines()[-30:])
        print("[FAIL] %s (exit %d)\n%s" % (label, p.returncode, tail), flush=True)
    else:
        lines = out.strip().splitlines()
        print("[OK] %s%s" % (label, (" | " + lines[-1]) if lines else ""), flush=True)
    return p.returncode, out


def llm_fix(json_path, schema_path, errors, label):
    """调 LiteLLM 让模型按 schema 重写整个 JSON 文件（就地覆盖）。"""
    schema = ""
    if schema_path and os.path.exists(schema_path):
        schema = open(schema_path, encoding="utf-8").read()[:9000]
    data = open(json_path, encoding="utf-8").read()
    prompt = (
        "你是 JSON 修复器。只输出修复后的完整 JSON（不要解释、不要 markdown 围栏）。\n"
        "只做满足校验所需的最小修改，其余内容原样保留；保持所有字段名/层级/ID 不变。\n\n"
        "【规则/结构说明】\n%s\n\n"
        "【当前 JSON】\n%s\n\n"
        "【质量门报错】\n%s\n\n"
        "输出完整 JSON："
    ) % (schema, data, errors[-5000:])
    body = {
        "model": FIX_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.1,
        "max_tokens": 32000,
    }
    req = urllib.request.Request(
        LITELLM_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + LITELLM_KEY},
    )
    with urllib.request.urlopen(req, timeout=900) as r:
        resp = json.loads(r.read().decode("utf-8"))
    content = resp["choices"][0]["message"]["content"]
    content = re.sub(r"^```[a-zA-Z]*\s*", "", content.strip())
    content = re.sub(r"\s*```$", "", content.strip())
    s, e = content.find("{"), content.rfind("}")
    obj = json.loads(content[s:e + 1])
    # 备份一份再覆盖
    bak = json_path + ".bak-" + time.strftime("%H%M%S")
    try:
        open(bak, "w", encoding="utf-8").write(data)
    except Exception:
        pass
    json.dump(obj, open(json_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[FIX] %s 已重写 %s（backup %s）" % (label, os.path.basename(json_path), os.path.basename(bak)), flush=True)


def validate_with_fix(tag, skill, json_path, schema_rel, cmd, label, retries, auto_fix, results):
    """跑 validate；失败时 auto-fix 重写 JSON 再跑，最多 retries 次。返回 (ok, last_output)。"""
    out = ""
    for attempt in range(retries + 1):
        rc, out = run(cmd, label if attempt == 0 else "%s [retry %d/%d]" % (label, attempt, retries))
        if rc == 0:
            results.append({"step": tag, "label": label, "ok": True, "attempts": attempt + 1})
            return True, out
        if attempt < retries and auto_fix:
            try:
                llm_fix(json_path, os.path.join(os.path.dirname(json_path), "..", schema_rel) if False else schema_rel,
                        out, label)
            except Exception as ex:
                print("[FIX] 自动修复调用失败:", ex, flush=True)
                break
        else:
            break
    results.append({"step": tag, "label": label, "ok": False, "attempts": retries + 1})
    return False, out


def pick(pattern_list, base):
    for pat in pattern_list:
        hits = sorted(glob.glob(os.path.join(base, "**", pat), recursive=True))
        if hits:
            return hits[0]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", required=True)
    ap.add_argument("--name", default=None)
    ap.add_argument("--book", default=None)
    ap.add_argument("--eps", default="1-3")
    ap.add_argument("--aspect", default="9:16")
    ap.add_argument("--style", default="末世废土国漫风格，2D 国漫半写实，电影感。")
    ap.add_argument("--skills-dir", default=None)
    ap.add_argument("--stage", choices=["all", "seed", "validate", "bridge"], default="all")
    ap.add_argument("--keep-going", action="store_true")
    ap.add_argument("--seed", type=int, default=77000)
    ap.add_argument("--retries", type=int, default=3, help="validate 失败后自动重写 JSON 重试次数（默认 3）")
    ap.add_argument("--no-auto-fix", action="store_true", help="关闭自动重写（失败直接停）")
    a = ap.parse_args()
    auto_fix = not a.no_auto_fix
    retries = max(0, a.retries)

    skills = find_skills_dir(a.skills_dir)
    demo = os.path.abspath(a.demo)
    name = a.name or os.path.basename(demo.rstrip("\\/"))
    print("skills:", skills)
    print("demo  :", demo, "| auto_fix:", auto_fix, "| retries:", retries)

    dirs = {k: os.path.join(demo, k) for k in ["outline", "characters", "art", "script", "staging", "storyboard"]}
    for d in dirs.values():
        os.makedirs(d, exist_ok=True)

    def P(pattern, subdir):
        f = pick(pattern, dirs[subdir]) or pick(pattern, demo)
        return f

    outline = P(["*-outline.json", "outline.json"], "outline")
    cast = P(["*-cast.json", "cast.json"], "characters")
    art = P(["*-art.json", "art.json"], "art")
    script = P(["*-script.json", "script.json"], "script")
    staging = P(["staging.json", "*-staging.json"], "staging")
    storyboard = P(["*-storyboard.json", "storyboard.json"], "storyboard")

    results = []
    schemas = {
        "outline": os.path.join(skills, "novel-outline", "references", "schema.md"),
        "characters": os.path.join(skills, "novel-characters", "references", "schema.md"),
        "art": os.path.join(skills, "novel-art", "references", "schema.md"),
        "script": os.path.join(skills, "novel-script", "references", "schema.md"),
        "staging": os.path.join(skills, "novel-staging", "references", "schema.md"),
        "storyboard": os.path.join(skills, "novel-storyboard", "references", "schema.md"),
    }

    # ---------- seed ----------
    if a.stage in ("all", "seed"):
        if outline:
            rc, out = run([_node(), os.path.join(skills, "novel-characters", "scripts", "novel-characters.mjs"),
                           "seed", outline], "seed characters")
            if rc == 0 and out.strip():
                open(os.path.join(dirs["characters"], "seed.json"), "w", encoding="utf-8").write(out)
            rc, out = run([_node(), os.path.join(skills, "novel-art", "scripts", "novel-art.mjs"),
                           "seed", outline], "seed art")
            if rc == 0 and out.strip() and not os.path.exists(os.path.join(dirs["art"], "art.json")):
                open(os.path.join(dirs["art"], "art.json"), "w", encoding="utf-8").write(out)
        if script:
            rc, out = run([_node(), os.path.join(skills, "novel-staging", "scripts", "novel-staging.mjs"),
                           "seed", script, "--art", art or "", "--outline", outline or ""], "seed staging")
            if rc == 0 and out.strip() and not os.path.exists(os.path.join(dirs["staging"], "staging.json")):
                open(os.path.join(dirs["staging"], "staging.json"), "w", encoding="utf-8").write(out)
        if outline:
            rc, out = run([_node(), os.path.join(skills, "novel-script", "scripts", "novel-script.mjs"),
                           "seed", outline, "--eps", a.eps], "seed script")
            if rc == 0 and out.strip() and not os.path.exists(os.path.join(dirs["script"], "script.json")):
                open(os.path.join(dirs["script"], "script.json"), "w", encoding="utf-8").write(out)
        if script:
            rc, out = run([_node(), os.path.join(skills, "novel-storyboard", "scripts", "novel-storyboard.mjs"),
                           "seed", script, "--eps", a.eps, "--aspect", a.aspect], "seed storyboard")
            if rc == 0 and out.strip() and not os.path.exists(os.path.join(dirs["storyboard"], "storyboard.json")):
                open(os.path.join(dirs["storyboard"], "storyboard.json"), "w", encoding="utf-8").write(out)
        outline = outline or P(["*-outline.json", "outline.json"], "outline")
        cast = cast or P(["*-cast.json", "cast.json"], "characters")
        art = art or P(["*-art.json", "art.json"], "art")
        script = script or P(["*-script.json", "script.json"], "script")
        staging = staging or P(["staging.json", "*-staging.json"], "staging")
        storyboard = storyboard or P(["*-storyboard.json", "storyboard.json"], "storyboard")

    # ---------- validate (with auto-fix retry) ----------
    if a.stage in ("all", "validate"):
        checks = []
        if outline:
            checks.append(("outline", "novel-outline", outline,
                           [_node(), os.path.join(skills, "novel-outline", "scripts", "novel-outline.mjs"),
                            "validate", outline], "novel-outline validate"))
        else:
            print("[WARN] 未找到 outline json")
        if cast and a.book:
            checks.append(("characters", "novel-characters", cast,
                           [_node(), os.path.join(skills, "novel-characters", "scripts", "novel-characters.mjs"),
                            "validate", cast, a.book], "novel-characters validate"))
        if art and cast:
            checks.append(("art", "novel-art", art,
                           [_node(), os.path.join(skills, "novel-art", "scripts", "novel-art.mjs"),
                            "validate", art, "--cast", cast], "novel-art validate"))
        if script and outline and art:
            checks.append(("script", "novel-script", script,
                           [_node(), os.path.join(skills, "novel-script", "scripts", "novel-script.mjs"),
                            "validate", script, "--outline", outline, "--art", art], "novel-script validate"))
        if staging and script and art:
            checks.append(("staging", "novel-staging", staging,
                           [_node(), os.path.join(skills, "novel-staging", "scripts", "novel-staging.mjs"),
                            "validate", staging, "--script", script, "--art", art], "novel-staging validate"))
        if storyboard and script:
            cmd = [_node(), os.path.join(skills, "novel-storyboard", "scripts", "novel-storyboard.mjs"),
                   "validate", storyboard, "--script", script]
            if outline:
                cmd += ["--outline", outline]
            if cast:
                cmd += ["--cast", cast]
            checks.append(("storyboard", "novel-storyboard", storyboard, cmd, "novel-storyboard validate (18 道门)"))

        fails = []
        for tag, skill, path, cmd, label in checks:
            ok, _ = validate_with_fix(tag, skill, path, schemas.get(tag), cmd, label,
                                      retries, auto_fix, results)
            if not ok:
                fails.append(tag)
        if fails:
            print("\n⛔ 质量门仍未通过：%s%s" % (", ".join(fails),
                  ("（已自动重写重试 %d 次）" % retries) if auto_fix else "（--no-auto-fix）"))
            if not a.keep_going:
                write_report(demo, results, False)
                sys.exit(1)

    # ---------- bridge + spec_gate ----------
    if a.stage in ("all", "bridge"):
        if not storyboard:
            print("[FAIL] 未找到 storyboard json，无法 bridge")
            write_report(demo, results, False)
            sys.exit(1)
        out_dir = dirs["storyboard"]
        rc, _ = run([sys.executable, os.path.join(HERE, "storyboard_bridge.py"), storyboard,
                     "--out", out_dir, "--style", a.style, "--seed", str(a.seed)], "bridge -> shots_spec")
        results.append({"step": "bridge", "label": "bridge -> shots_spec", "ok": rc == 0})
        spec = os.path.join(out_dir, "shots_spec_bridge.json")
        if rc == 0 and os.path.exists(spec):
            ok, _ = validate_with_fix("spec_gate", "h3drama", spec,
                                      os.path.join(HERE, "STORYBOARD_RULES.md"),
                                      [sys.executable, os.path.join(HERE, "spec_gate.py"), spec],
                                      "h3drama spec_gate", 1, False, results)
        else:
            ok = False

    ok = all(r["ok"] for r in results)
    write_report(demo, results, ok)
    print("\n===== SUMMARY =====")
    for r in results:
        print(("  ✓ " if r["ok"] else "  ✗ ") + r["label"])
    print("ALL PASS ✓" if ok else "SOME FAILED ✗")
    sys.exit(0 if ok else 1)


def write_report(demo, results, ok):
    rep = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "ok": ok, "steps": results}
    try:
        json.dump(rep, open(os.path.join(demo, "pipeline_report.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
    except Exception:
        pass


if __name__ == "__main__":
    main()
