"""h3drama assemble: concat H3 clips (each has native audio) into final.mp4 and QC."""
import json, os, subprocess, sys

FFMPEG = r"E:\ffmpeg-5.1.2-essentials_build\bin\ffmpeg.exe"
FFPROBE = r"E:\ffmpeg-5.1.2-essentials_build\bin\ffprobe.exe"


def probe(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-show_entries",
                          "stream=codec_type,codec_name,width,height,r_frame_rate,nb_frames:format=duration",
                          "-of", "json", path], capture_output=True, text=True).stdout
    return json.loads(out)


def main(clips_dir, out_path):
    clips = sorted([f for f in os.listdir(clips_dir)
                    if f.lower().endswith(".mp4") and not f.startswith("_") and not f.startswith("final")])
    lst = os.path.join(clips_dir, "_concat.txt")
    with open(lst, "w", encoding="utf-8") as f:
        for c in clips:
            f.write("file '%s'\n" % os.path.join(clips_dir, c).replace("\\", "/"))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp = out_path + ".tmp.mp4"
    cmd = [FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c:v", "libx264", "-crf", "18", "-preset", "medium",
           "-pix_fmt", "yuv420p", "-r", "24", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", tmp]
    subprocess.run(cmd, check=True)
    os.replace(tmp, out_path)
    print("final ->", out_path)
    for c in clips:
        p = probe(os.path.join(clips_dir, c))
        v = [s for s in p["streams"] if s["codec_type"] == "video"][0]
        a = [s for s in p["streams"] if s["codec_type"] == "audio"]
        print(c, v.get("width"), v.get("height"), v.get("r_frame_rate"), v.get("nb_frames"), "audio" if a else "NO-AUDIO", p["format"].get("duration"))
    print("TOTAL", probe(out_path)["format"].get("duration"))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
