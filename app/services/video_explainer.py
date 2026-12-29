import os, json, hashlib, asyncio
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import edge_tts
from moviepy import ImageClip, AudioFileClip, concatenate_videoclips
from google import genai
from dotenv import load_dotenv

OUT_DIR = Path("app/data/videos")
OUT_DIR.mkdir(parents=True, exist_ok=True)

def _build_scenes(question: str, answer: str, language: str) -> list[dict]:
    load_dotenv(".env", override=True)
    c = genai.Client(api_key=os.getenv("GEMINI_API_KEY", "").strip())
    prompt = f"""
Create a 4-scene educational explainer video storyboard for an Indian K-12 student in {language}.
Question: {question}
Answer reference: {answer[:1500]}

Return STRICTLY a JSON list of 4 objects:
[{{"title": "Short Scene Title", "bullets": ["point 1", "point 2", "point 3"], "narration": "1-2 clear spoken sentences explaining this scene"}}]
"""
    raw = c.models.generate_content(model="gemini-3.5-flash-lite", contents=prompt).text
    cleaned = raw.strip().removeprefix("```json").removesuffix("```").strip()
    return json.loads(cleaned)

def _render_slide(scene: dict, idx: int, total: int, img_path: Path):
    w, h = 1280, 720
    img = Image.new("RGB", (w, h), color=(18, 22, 32))
    draw = ImageDraw.Draw(img)

    # Top accent bar & progress indicator
    draw.rectangle([0, 0, w, 10], fill=(79, 140, 255))
    prog_w = int((idx / total) * w)
    draw.rectangle([0, h - 10, prog_w, h], fill=(79, 140, 255))

    try:
        title_font = ImageFont.truetype("arialbd.ttf", 46)
        body_font = ImageFont.truetype("arial.ttf", 30)
        small_font = ImageFont.truetype("arial.ttf", 22)
    except OSError:
        title_font = body_font = small_font = ImageFont.load_default()

    # Scene badge & title
    draw.rounded_rectangle([60, 50, 240, 95], radius=10, fill=(38, 52, 82))
    draw.text((80, 60), f"Scene {idx} / {total}", fill=(160, 200, 255), font=small_font)
    draw.text((60, 120), scene.get("title", ""), fill=(255, 255, 255), font=title_font)

    # Bullet card
    draw.rounded_rectangle([60, 200, w - 60, h - 80], radius=18, fill=(28, 34, 48), outline=(65, 80, 110), width=2)
    y = 245
    for b in scene.get("bullets", [])[:4]:
        draw.ellipse([100, y + 10, 118, y + 28], fill=(79, 140, 255))
        draw.text((140, y), b[:72], fill=(230, 236, 245), font=body_font)
        y += 88

    img.save(img_path)

async def _tts_async(text: str, voice: str, out_path: Path):
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(str(out_path))

def generate_explainer_video(question: str, answer: str, language: str = "English") -> str:
    key = hashlib.md5(f"{question}|{language}".encode("utf-8")).hexdigest()[:12]
    mp4_path = OUT_DIR / f"explain_{key}.mp4"
    if mp4_path.exists():
        return str(mp4_path)

    scenes = _build_scenes(question, answer, language)
    voice = "hi-IN-SwaraNeural" if language == "Hindi" else "en-IN-NeerjaNeural"

    clips = []
    for i, scene in enumerate(scenes, start=1):
        img_path = OUT_DIR / f"{key}_{i}.png"
        aud_path = OUT_DIR / f"{key}_{i}.mp3"
        _render_slide(scene, i, len(scenes), img_path)
        asyncio.run(_tts_async(scene.get("narration", scene.get("title", "")), voice, aud_path))

        audio = AudioFileClip(str(aud_path))
        clip = ImageClip(str(img_path)).with_duration(audio.duration + 0.4).with_audio(audio)
        clips.append(clip)

    final = concatenate_videoclips(clips, method="compose")
    final.write_videofile(str(mp4_path), fps=6, codec="libx264", audio_codec="aac", logger=None)

    for c in clips:
        c.close()
    final.close()
    return str(mp4_path)
