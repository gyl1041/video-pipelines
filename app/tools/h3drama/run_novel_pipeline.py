# -*- coding: utf-8 -*-
"""run_novel_pipeline.py — shuohao-skills 上游(大纲/角色/美术/剧本/站位/分镜) 串联 + 接入 h3drama。

做什么（确定性部分，创意/写稿仍由 agent 按各 skill 的 SKILL.md 完成）：
  1) 按约定目录发现 <demo>/{outline,characters,art,script,staging,storyboard} 里的产物
  2) 依次跑每个 skill 的 validate（门禁不过就停）
  3) 跑 novel-storyboard 的 18 道门
  4) 调 storyboard_bridge.py → shots_spec_bridge.json / assets_spec_bridge.json
  5) 调 spec_gate.py（h3drama 硬门禁）
  6) 汇总打印，写 <demo>/pipeline_report.json

用法：
  python run_novel_pipeline.py --demo E:\\AI\\projects\\h3drama\\<剧> --name <剧名> --eps 1-3 --aspect 9:16
  python run_novel_pipeline.py --demo <dir> --stage seed     # 只生成各阶段 seed 骨架（需要已有上游 json）
  python run_novel_pipeline.py --demo <dir> --stage validate # 只 validate
  python run_novel_pipeline.py --demo <dir> --stage bridge   # 只 bridge + spec_gate
"""
import argparse
import glob
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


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
        tail = "\n".join(out.strip().splitlines()[-25:])
        print("[FAIL] %s (exit %d)\n%s" % (label, p.returncode, tail), flush=True)
    else:
        lines = out.strip().splitlines()
        print("[OK] %s%s" % (label, (" | " + lines[-1]) if lines else ""), flush=True)
    return p.returncode, out


def pick(pattern_list, base):
    for pat in pattern_list:
        hits = sorted(glob.glob(os.path.join(base, "**", pat), recursive=True))
        if hits:
            return hits[0]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", required=True, help="项目/demo 目录（含 outline/characters/art/script/staging/storyboard 子目录）")
    ap.add_argument("--name", default=None, help="剧名（用于 <剧名>-outline.json 等）")
    ap.add_argument("--book", default=None, help="原书 txt（novel-characters validate 需要）")
    ap.add_argument("--eps", default="1-3", help="集范围（seed 用），默认 1-3")
    ap.add_argument("--aspect", default="9:16", help="画幅 9:16 或 16:9，默认 9:16")
    ap.add_argument("--style", default="末世废土国漫风格，2D 国漫半写实，电影感。", help="风格前缀（bridge 用）")
    ap.add_argument("--skills-dir", default=None)
    ap.add_argument("--stage", choices=["all", "seed", "validate", "bridge"], default="all")
    ap.add_argument("--keep-going", action="store_true", help="validate 失败也继续")
    ap.add_argument("--seed", type=int, default=77000)
    a = ap.parse_args()

    skills = find_skills_dir(a.skills_dir)
    demo = os.path.abspath(a.demo)
    name = a.name or os.path.basename(demo.rstrip("\\/"))
    print("skills:", skills)
    print("demo  :", demo)

    # 约定目录
    dirs = {k: os.path.join(demo, k) for k in ["outline", "characters", "art", "script", "staging", "storyboard"]}
    for d in dirs.values():
        os.makedirs(d, exist_ok=True)

    def P(tag, pattern, subdir):
        f = pick(pattern, dirs[subdir])
        if not f:
            f = pick(pattern, demo)
        return f

    outline = P("outline", ["*-outline.json", "outline.json"], "outline")
    cast = P("cast", ["*-cast.json", "cast.json"], "characters")
    art = P("art", ["*-art.json", "art.json"], "art")
    script = P("script", ["*-script.json", "script.json"], "script")
    staging = P("staging", ["staging.json", "*-staging.json"], "staging")
    storyboard = P("storyboard", ["*-storyboard.json", "storyboard.json"], "storyboard")

    results = []

    def svc(tag, cmd, label):
        rc, out = run(cmd, label)
        results.append({"step": tag, "label": label, "ok": rc == 0, "cmd": cmd})
        return rc

    # ---------- seed ----------
    if a.stage in ("all", "seed"):
        if outline:
            rc, out = run([_node(), os.path.join(skills, "novel-characters", "scripts", "novel-characters.mjs"),
                           "seed", outline], "seed characters")
            if rc == 0 and out.strip():
                open(os.path.join(dirs["characters"], "seed.json"), "w", encoding="utf-8").write(out)
            rc, out = run([_node(), os.path.join(skills, "novel-art", "scripts", "novel-art.mjs"),
                           "seed", outline], "seed art")
            if rc == 0 and out.strip():
                open(os.path.join(dirs["art"], "art.json"), "w", encoding="utf-8").write(out)
        if script:
            rc, out = run([_node(), os.path.join(skills, "novel-staging", "scripts", "novel-staging.mjs"),
                           "seed", script, "--art", art or "", "--outline", outline or ""], "seed staging")
            if rc == 0 and out.strip():
                open(os.path.join(dirs["staging"], "staging.json"), "w", encoding="utf-8").write(out)
        if outline:
            rc, out = run([_node(), os.path.join(skills, "novel-script", "scripts", "novel-script.mjs"),
                           "seed", outline, "--eps", a.eps], "seed script")
            if rc == 0 and out.strip():
                open(os.path.join(dirs["script"], "script.json"), "w", encoding="utf-8").write(out)
        if script:
            rc, out = run([_node(), os.path.join(skills, "novel-storyboard", "scripts", "novel-storyboard.mjs"),
                           "seed", script, "--eps", a.eps, "--aspect", a.aspect], "seed storyboard")
            if rc == 0 and out.strip():
                open(os.path.join(dirs["storyboard"], "storyboard.json"), "w", encoding="utf-8").write(out)
        # 重新发现
        outline = outline or P("outline", ["*-outline.json", "outline.json"], "outline")
        cast = cast or P("cast", ["*-cast.json", "cast.json"], "characters")
        art = art or P("art", ["*-art.json", "art.json"], "art")
        script = script or P("script", ["*-script.json", "script.json"], "script")
        staging = staging or P("staging", ["staging.json", "*-staging.json"], "staging")
        storyboard = storyboard or P("storyboard", ["*-storyboard.json", "storyboard.json"], "storyboard")

    # ---------- validate ----------
    fails = 0
    if a.stage in ("all", "validate"):
        if outline:
            fails += svc("outline", [_node(), os.path.join(skills, "novel-outline", "scripts", "novel-outline.mjs"),
                                     "validate", outline], "novel-outline validate") and not a.keep_going
        else:
            print("[WARN] 未找到 outline json")
        if cast and a.book:
            fails += svc("characters", [_node(), os.path.join(skills, "novel-characters", "scripts", "novel-characters.mjs"),
                                        "validate", cast, a.book], "novel-characters validate") and not a.keep_going
        if art and cast:
            fails += svc("art", [_node(), os.path.join(skills, "novel-art", "scripts", "novel-art.mjs"),
                                 "validate", art, "--cast", cast], "novel-art validate") and not a.keep_going
        if script and outline and art:
            fails += svc("script", [_node(), os.path.join(skills, "novel-script", "scripts", "novel-script.mjs"),
                                    "validate", script, "--outline", outline, "--art", art], "novel-script validate") and not a.keep_going
        if staging and script and art:
            fails += svc("staging", [_node(), os.path.join(skills, "novel-staging", "scripts", "novel-staging.mjs"),
                                     "validate", staging, "--script", script, "--art", art], "novel-staging validate") and not a.keep_going
        if storyboard and script:
            cmd = [_node(), os.path.join(skills, "novel-storyboard", "scripts", "novel-storyboard.mjs"),
                   "validate", storyboard, "--script", script]
            if outline:
                cmd += ["--outline", outline]
            if cast:
                cmd += ["--cast", cast]
            fails += svc("storyboard", cmd, "novel-storyboard validate (18 道门)") and not a.keep_going
        if fails:
            print("\n⛔ 质量门未通过，停止（修完重跑；--keep-going 可继续跑 bridge）")
            if not a.keep_going:
                write_report(demo, results, None)
                sys.exit(1)

    # ---------- bridge + spec_gate ----------
    if a.stage in ("all", "bridge"):
        if not storyboard:
            print("[FAIL] 未找到 storyboard json，无法 bridge")
            write_report(demo, results, None)
            sys.exit(1)
        out_dir = dirs["storyboard"]
        rc = svc("bridge", [sys.executable, os.path.join(HERE, "storyboard_bridge.py"), storyboard,
                            "--out", out_dir, "--style", a.style, "--seed", str(a.seed)], "bridge -> shots_spec")
        spec = os.path.join(out_dir, "shots_spec_bridge.json")
        if rc == 0 and os.path.exists(spec):
            svc("spec_gate", [sys.executable, os.path.join(HERE, "spec_gate.py"), spec], "h3drama spec_gate")
        else:
            fails += 1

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
