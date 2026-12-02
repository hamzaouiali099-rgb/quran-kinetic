"""
فيديو قرآني (9:16) بأسلوب "الكلمة المتوهجة":
- الكلمة المقروءة تظهر كبيرة بلون متوهج مع تشويش خفيف
- الآية كاملة بخط خافت أسفلها، والكلمة الحالية مضيئة داخلها
- رقم الآية داخل دائرة
- خلفية: assets/bg.mp4 (فيديو) أو assets/bg.jpg (صورة) أو خلفية مولّدة

توقيت الكلمات تقديري: يُوزَّع زمن كل آية على كلماتها بحسب طولها.
النص: api.alquran.cloud   |   الصوت: everyayah.com (العفاسي)
"""
import bisect
import math
import os
import random
import subprocess
import unicodedata
from pathlib import Path

import requests
from PIL import (Image, ImageChops, ImageDraw, ImageFilter, ImageFont,
                 ImageOps, features)

# ---------- الإعدادات (من المتغيرات) ----------
SURAH = int(os.environ.get("SURAH", "104"))
FROM_AYAH = int(os.environ.get("FROM_AYAH") or "1")
TO_AYAH = int(os.environ.get("TO_AYAH") or "999")
TITLE = os.environ.get("TITLE", "").strip()
BASMALA = os.environ.get("BASMALA", "0").strip() == "1"

RECITER = "Yasser_Ad-Dussary_128kbps"
RECITER_NAME = "ياسر الدوسري"
W, H = 1080, 1920
BW, BH = 1620, 2880
FPS = 30
GOLD = (212, 175, 55, 255)
PALETTE = [(0, 229, 255), (255, 255, 255), (255, 214, 10),
           (255, 255, 255), (255, 59, 48)]
TOP, BOTTOM = (10, 14, 24), (2, 3, 8)

BG_VIDEO = Path("assets/bg.mp4")
BG_IMAGE = Path("assets/bg.jpg")
FONT_FILE = Path("assets/font.ttf")

BIG_Y = 640                     # مركز الكلمة الكبيرة
TEXT_TOP, TEXT_BOT = 900, 1330  # منطقة الآية الخافتة
REC_Y = 1400

OUT = Path("output")
TMP = Path("tmp")
OUT.mkdir(exist_ok=True)
TMP.mkdir(exist_ok=True)

USE_RAQM = features.check("raqm")
if not USE_RAQM:
    import arabic_reshaper
    from bidi.algorithm import get_display


def shape(text):
    if USE_RAQM:
        return text
    return get_display(arabic_reshaper.reshape(text))


def tkw():
    return {"direction": "rtl", "language": "ar"} if USE_RAQM else {}


def find_font():
    if FONT_FILE.exists():
        return str(FONT_FILE)
    r = subprocess.run(["fc-match", "-f", "%{file}", "Amiri"],
                       capture_output=True, text=True)
    print("Font:", r.stdout.strip())
    return r.stdout.strip()


FONT_PATH = find_font()


def to_arabic_digits(n):
    return str(n).translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))


# ---------- النص والصوت ----------
def get_texts():
    r = requests.get(
        f"https://api.alquran.cloud/v1/surah/{SURAH}/quran-uthmani", timeout=30)
    r.raise_for_status()
    data = r.json()["data"]
    ayahs = []
    for a in data["ayahs"]:
        n, t = a["numberInSurah"], a["text"]
        if n == 1 and SURAH not in (1, 9):
            t = " ".join(t.split()[4:])
        ayahs.append((n, t))
    b = requests.get(
        "https://api.alquran.cloud/v1/ayah/1:1/quran-uthmani", timeout=30)
    b.raise_for_status()
    return data["name"], b.json()["data"]["text"], ayahs


def download_audio(surah, ayah):
    path = TMP / f"{surah:03d}{ayah:03d}.mp3"
    if not path.exists():
        url = f"https://everyayah.com/data/{RECITER}/{surah:03d}{ayah:03d}.mp3"
        r = requests.get(url, timeout=60)
        r.raise_for_status()
        path.write_bytes(r.content)
    return path


def audio_to_wav(src, idx, tail):
    """يقصّ الصمت من البداية والنهاية ويُبقي ذيلًا قصيرًا."""
    out = TMP / f"a_{idx}.wav"
    af = ("silenceremove=start_periods=1:start_silence=0.05:"
          "start_threshold=-48dB,areverse,"
          f"silenceremove=start_periods=1:start_silence={tail}:"
          "start_threshold=-48dB,areverse")
    subprocess.run(["ffmpeg", "-y", "-i", str(src), "-af", af,
                    "-ar", "44100", "-ac", "2", str(out)],
                   check=True, stderr=subprocess.DEVNULL)
    return out


def duration(path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


# ---------- توقيت الكلمات (تقديري) ----------
def tokenize(text):
    """يقسّم النص إلى كلمات، ويُلصق علامات الوقف المنفردة بالكلمة السابقة."""
    words = []
    for tok in text.split():
        has_letter = any(unicodedata.category(c).startswith("L") for c in tok)
        if words and not has_letter:
            words[-1] += tok
        else:
            words.append(tok)
    return words


def weight(word):
    letters = [c for c in word
               if not unicodedata.category(c).startswith("M") and c != "ـ"]
    return max(2, len(letters))


def word_times(words, start, end):
    ws = [weight(w) for w in words]
    ws[-1] *= 1.4
    total = sum(ws)
    t, out = start, []
    for w in ws:
        d = (end - start) * w / total
        out.append((t, t + d))
        t += d
    return out


# ---------- الرسم ----------
def make_static(title):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle([40, 40, W - 40, H - 40], outline=GOLD, width=3)
    d.rectangle([54, 54, W - 54, H - 54], outline=GOLD[:3] + (110,), width=1)
    f = ImageFont.truetype(FONT_PATH, 76)
    d.text((W // 2, 150), shape(title), font=f, fill=GOLD,
           anchor="ma", **tkw())
    f2 = ImageFont.truetype(FONT_PATH, 48)
    d.text((W // 2, REC_Y), shape(RECITER_NAME), font=f2,
           fill=GOLD[:3] + (200,), anchor="ma", **tkw())
    return img


def layout_words(words, size):
    font = ImageFont.truetype(FONT_PATH, size)
    space = font.getlength(shape(" "), **tkw()) or size * 0.3
    max_w = W - 220
    lines, cur, cur_w = [], [], 0
    for i, w in enumerate(words):
        wl = font.getlength(shape(w), **tkw())
        add = wl + (space if cur else 0)
        if cur and cur_w + add > max_w:
            lines.append(cur)
            cur, cur_w = [], 0
            add = wl
        cur.append((w, i, wl))
        cur_w += add
    if cur:
        lines.append(cur)
    return font, lines, space


def make_dim_layer(words, ayah_no, active, color):
    avail = TEXT_BOT - TEXT_TOP
    size = 78
    while True:
        font, lines, space = layout_words(words, size)
        line_h = int(size * 1.8)
        if len(lines) * line_h <= avail or size <= 40:
            break
        size -= 4
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d, g = ImageDraw.Draw(layer), ImageDraw.Draw(glow)
    y = TEXT_TOP + (avail - len(lines) * line_h) // 2
    last_left, last_y = W / 2, y
    for line in lines:
        total = sum(w[2] for w in line) + space * (len(line) - 1)
        x = (W + total) / 2
        for w, i, wl in line:
            if i == active:
                g.text((x, y), shape(w), font=font, fill=color + (255,),
                       anchor="ra", **tkw())
                d.text((x, y), shape(w), font=font, fill=(255, 255, 255, 255),
                       anchor="ra", **tkw())
            else:
                d.text((x, y), shape(w), font=font, fill=(255, 255, 255, 105),
                       anchor="ra", **tkw())
            x -= wl + space
        last_left, last_y = x + space, y
        y += line_h
    glow = glow.filter(ImageFilter.GaussianBlur(14))
    layer = Image.alpha_composite(glow, layer)

    if ayah_no:
        cd = ImageDraw.Draw(layer)
        cx = max(90, last_left - 62)
        cy = last_y + size * 0.62
        cd.ellipse([cx - 34, cy - 34, cx + 34, cy + 34], outline=GOLD, width=3)
        fnum = ImageFont.truetype(FONT_PATH, 34)
        cd.text((cx, cy), shape(to_arabic_digits(ayah_no)), font=fnum,
                fill=GOLD, anchor="mm", **tkw())
    return layer


def make_big_layer(word, color):
    size = 250
    while size > 80:
        font = ImageFont.truetype(FONT_PATH, size)
        if font.getlength(shape(word), **tkw()) <= W - 200:
            break
        size -= 10
    font = ImageFont.truetype(FONT_PATH, size)
    pos = (W // 2, 260)
    glow = Image.new("RGBA", (W, 520), (0, 0, 0, 0))
    ImageDraw.Draw(glow).text(pos, shape(word), font=font,
                              fill=color + (255,), anchor="mm", **tkw())
    glow = glow.filter(ImageFilter.GaussianBlur(26))
    canvas = Image.alpha_composite(glow, glow)
    sharp = Image.new("RGBA", (W, 520), (0, 0, 0, 0))
    ImageDraw.Draw(sharp).text(pos, shape(word), font=font,
                               fill=color + (255,), anchor="mm", **tkw())
    return Image.alpha_composite(canvas, sharp)


def glitch(frame, rnd):
    for _ in range(rnd.randint(2, 4)):
        y0 = rnd.randint(BIG_Y - 220, BIG_Y + 200)
        h = rnd.randint(10, 38)
        dx = rnd.choice([-1, 1]) * rnd.randint(18, 70)
        strip = frame.crop((0, y0, W, y0 + h))
        frame.paste(ImageChops.offset(strip, dx, 0), (0, y0))
    d = ImageDraw.Draw(frame)
    for _ in range(rnd.randint(1, 3)):
        x = rnd.randint(0, W - 200)
        y = rnd.randint(BIG_Y - 240, BIG_Y + 240)
        d.rectangle([x, y, x + rnd.randint(60, 200), y + rnd.randint(5, 12)],
                    fill=(0, 0, 0, 230))


# ---------- الخلفية ----------
def make_background():
    if BG_IMAGE.exists():
        img = ImageOps.fit(Image.open(BG_IMAGE).convert("RGB"), (BW, BH))
        return Image.blend(img, Image.new("RGB", (BW, BH), (0, 0, 0)), 0.55)
    img = Image.new("RGB", (BW, BH))
    d = ImageDraw.Draw(img)
    for y in range(BH):
        t = y / BH
        c = tuple(int(TOP[i] * (1 - t) + BOTTOM[i] * t) for i in range(3))
        d.line([(0, y), (BW, y)], fill=c)
    glow = Image.new("RGBA", (BW, BH), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    rnd = random.Random(11)
    for _ in range(14):
        r = rnd.randint(120, 300)
        x, y = rnd.randint(0, BW), rnd.randint(0, BH)
        col = rnd.choice([(0, 190, 255), (255, 60, 60), (230, 230, 255)])
        g.ellipse([x - r, y - r, x + r, y + r],
                  fill=col + (rnd.randint(14, 34),))
    glow = glow.filter(ImageFilter.GaussianBlur(70))
    return Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")


def bg_input_and_filter(total):
    if BG_VIDEO.exists():
        inp = ["-stream_loop", "-1", "-t", f"{total}", "-i", str(BG_VIDEO)]
        flt = (f"scale={W}:{H}:force_original_aspect_ratio=increase,"
               f"crop={W}:{H},fps={FPS},"
               "drawbox=0:0:iw:ih:color=black@0.45:t=fill,format=yuv420p")
    else:
        bg = TMP / "bg.png"
        make_background().save(bg)
        inp = ["-framerate", str(FPS), "-loop", "1", "-t", f"{total}",
               "-i", str(bg)]
        flt = ("zoompan=z='min(1+0.00012*on,1.35)':"
               "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
               f"d=1:s={W}x{H}:fps={FPS},format=yuv420p")
    return inp, flt


# ---------- التشغيل ----------
def main():
    name, basmala, ayahs = get_texts()
    title = TITLE or name

    items = []  # (نص، رقم آية، سورة صوت، آية صوت)
    if BASMALA and SURAH not in (1, 9) and FROM_AYAH == 1:
        items.append((basmala, 0, 1, 1))
    for n, t in ayahs:
        if FROM_AYAH <= n <= TO_AYAH:
            items.append((t, n, SURAH, n))
    if not items:
        raise SystemExit("لا توجد آيات في هذا النطاق")

    tails = [0.7 if i == len(items) - 1 else 0.3 for i in range(len(items))]
    wavs, durs = [], []
    for idx, (text, n, s, a) in enumerate(items):
        print("Ayah", s, a)
        wav = audio_to_wav(download_audio(s, a), idx, tails[idx])
        wavs.append(wav)
        durs.append(duration(wav))

    lst = TMP / "audio_list.txt"
    lst.write_text("".join(f"file '{w.name}'\n" for w in wavs))
    audio = TMP / "audio_all.wav"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i",
                    str(lst), "-c", "copy", str(audio)],
                   check=True, stderr=subprocess.DEVNULL)

    starts, t0 = [], 0.0
    for d in durs:
        starts.append(t0)
        t0 += d
    total = round(t0 + 0.2, 2)
    wt = []
    for i, (text, n, s, a) in enumerate(items):
        wt.append(word_times(tokenize(text), starts[i] + 0.05,
                             starts[i] + durs[i] - tails[i]))

    static = make_static(title)
    rnd = random.Random(5)
    dim_cache, big_cache, scaled_cache, color_of = {}, {}, {}, {}
    counter = 0
    for i, (text, n, s, a) in enumerate(items):
        for k in range(len(tokenize(text))):
            color_of[(i, k)] = PALETTE[counter % len(PALETTE)]
            counter += 1

    bg_inp, bg_flt = bg_input_and_filter(total)
    n_frames = int(math.ceil(total * FPS))
    last_no = min(TO_AYAH, ayahs[-1][0])
    final = OUT / f"kinetic_{SURAH}_{FROM_AYAH}-{last_no}.mp4"
    log = open(TMP / "ffmpeg.log", "w")
    cmd = (["ffmpeg", "-y"] + bg_inp +
           ["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}",
            "-framerate", str(FPS), "-i", "pipe:0", "-i", str(audio),
            "-filter_complex",
            f"[0:v]{bg_flt}[bg];[bg][1:v]overlay=0:0:shortest=1,"
            f"fade=t=in:st=0:d=0.4,fade=t=out:st={total - 0.5:.2f}:d=0.5,"
            "format=yuv420p[vout]",
            "-map", "[vout]", "-map", "2:a",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-r", str(FPS),
            "-c:a", "aac", "-b:a", "192k", "-t", f"{total}", str(final)])
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=log)

    print("Frames:", n_frames)
    try:
        for f in range(n_frames):
            t = f / FPS
            ai = max(0, bisect.bisect_right(starts, t) - 1)
            words = tokenize(items[ai][0])
            active, onset = None, 0.0
            for k, (ws, we) in enumerate(wt[ai]):
                if t >= ws:
                    active, onset = k, ws
            stage = int((t - onset) * FPS) if active is not None else 99

            key = (ai, active)
            if key not in dim_cache:
                col = color_of.get(key, (255, 255, 255))
                dim_cache[key] = make_dim_layer(words, items[ai][1], active, col)
            frame = Image.alpha_composite(static, dim_cache[key])

            if active is not None:
                if key not in big_cache:
                    big_cache[key] = make_big_layer(words[active],
                                                    color_of[key])
                big = big_cache[key]
                if stage < 6:
                    p = stage / 6
                    sc = 0.75 + 0.25 * (1 - (1 - p) ** 3)
                    sk = (key, stage)
                    if sk not in scaled_cache:
                        scaled_cache[sk] = big.resize(
                            (int(W * sc), int(520 * sc)), Image.LANCZOS)
                    big = scaled_cache[sk]
                frame.alpha_composite(
                    big, ((W - big.width) // 2, BIG_Y - big.height // 2))
                if stage < 3 and rnd.random() < 0.8:
                    glitch(frame, rnd)
            proc.stdin.write(frame.tobytes())
    except BrokenPipeError:
        pass
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
    proc.wait()
    log.close()
    if proc.returncode != 0:
        print(open(TMP / "ffmpeg.log").read()[-3000:])
        raise SystemExit("ffmpeg failed")
    print("Done:", final)


if __name__ == "__main__":
    main()
