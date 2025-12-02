import os
from typing import List, Dict, Any, Optional, Tuple
import numpy as np
from PIL import Image
import re


# -------------------------------------------------
# 🎬 MoviePy setup (supports MoviePy 2.x and 1.x)
# -------------------------------------------------
MOVIEPY_AVAILABLE = False
MOVIEPY_VERSION = 0

try:
    from moviepy import ImageClip, AudioFileClip, CompositeAudioClip, CompositeVideoClip, VideoClip, vfx
    MOVIEPY_AVAILABLE = True
    MOVIEPY_VERSION = 2
    print("🎬 MoviePy 2.x detected and loaded")
except ImportError:
    try:
        import moviepy.editor as mpe
        MOVIEPY_AVAILABLE = True
        MOVIEPY_VERSION = 1
        print("🎬 MoviePy 1.x detected and loaded")
    except ImportError as e:
        print(f"⚠️ MoviePy not available: {e}")
        print("Please install: pip install moviepy")

# Configure imageio-ffmpeg
try:
    import imageio_ffmpeg
    os.environ["IMAGEIO_FFMPEG_EXE"] = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:
    pass


# -------------------------------------------------
# Utility functions
# -------------------------------------------------
def _ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def _get_audio_duration_seconds(audio_path: str) -> float:
    """Get audio duration using pydub."""
    try:
        from pydub import AudioSegment
        seg = AudioSegment.from_file(audio_path)
        return seg.duration_seconds
    except Exception:
        return 0.0


def _estimate_scene_duration(audio_path: Optional[str], min_seconds: float, head_pad: float, tail_pad: float) -> float:
    """Estimate scene duration based on audio file or minimum fallback."""
    duration = min_seconds
    if audio_path and os.path.exists(audio_path):
        d = _get_audio_duration_seconds(audio_path)
        if d > 0:
            duration = max(min_seconds, d + head_pad + tail_pad)
        else:
            try:
                if MOVIEPY_VERSION == 2:
                    with AudioFileClip(audio_path) as audio:
                        duration = max(min_seconds, audio.duration + head_pad + tail_pad)
                elif MOVIEPY_VERSION == 1:
                    audio = mpe.AudioFileClip(audio_path)
                    duration = max(min_seconds, audio.duration + head_pad + tail_pad)
                    audio.close()
            except Exception:
                duration = max(min_seconds, head_pad + tail_pad)
    return duration


def _apply_ken_burns_v2(clip, duration: float, scene_num: int, kb_zoom_start: float, kb_zoom_end: float, kb_pan: str, resolution: Tuple[int, int]):
    """Apply Ken Burns effect for MoviePy 2.x"""
    w, h = resolution
    
    # Get base frame once for efficiency
    base_frame = clip.get_frame(0)
    base_img = Image.fromarray(base_frame.astype(np.uint8))
    
    def make_frame(t):
        progress = min(1.0, max(0.0, t / duration)) if duration > 0 else 0
        zoom = kb_zoom_start + (kb_zoom_end - kb_zoom_start) * progress
        
        # Calculate pan direction
        pan_strength = 0.06
        dx, dy = 0, 0
        if kb_pan == "left" or (kb_pan == "auto" and scene_num % 4 == 1):
            dx = -pan_strength * progress
        elif kb_pan == "right" or (kb_pan == "auto" and scene_num % 4 == 2):
            dx = pan_strength * progress
        elif kb_pan == "up" or (kb_pan == "auto" and scene_num % 4 == 3):
            dy = -pan_strength * progress
        elif kb_pan == "down" or (kb_pan == "auto" and scene_num % 4 == 0):
            dy = pan_strength * progress
        
        # Zoom image
        zoomed_w = max(w, int(base_img.width * zoom))
        zoomed_h = max(h, int(base_img.height * zoom))
        img_zoomed = base_img.resize((zoomed_w, zoomed_h), Image.LANCZOS)
        zoomed = np.array(img_zoomed, dtype=np.uint8)
        
        # Calculate crop with pan
        center_x = zoomed_w // 2 + int(w * dx)
        center_y = zoomed_h // 2 + int(h * dy)
        
        x1 = max(0, min(center_x - w // 2, zoomed_w - w))
        y1 = max(0, min(center_y - h // 2, zoomed_h - h))
        x2 = min(zoomed_w, x1 + w)
        y2 = min(zoomed_h, y1 + h)
        
        cropped = zoomed[y1:y2, x1:x2]
        
        # Ensure correct output size
        if cropped.shape[0] != h or cropped.shape[1] != w:
            output = np.zeros((h, w, 3), dtype=np.uint8)
            h_crop = min(cropped.shape[0], h)
            w_crop = min(cropped.shape[1], w)
            output[:h_crop, :w_crop] = cropped[:h_crop, :w_crop]
            return output
            
        return cropped
    
    return VideoClip(make_frame, duration=duration)


def _apply_ken_burns_v1(clip, duration: float, scene_num: int, kb_zoom_start: float, kb_zoom_end: float, kb_pan: str, resolution: Tuple[int, int]):
    """Apply Ken Burns effect for MoviePy 1.x"""
    from moviepy.editor import vfx as vfx1
    
    w, h = resolution
    
    def zoom_func(t):
        progress = min(1.0, max(0.0, t / duration)) if duration > 0 else 0
        return kb_zoom_start + (kb_zoom_end - kb_zoom_start) * progress
    
    zclip = clip.fx(vfx1.resize, lambda t: zoom_func(t))
    
    def pos_func(t):
        progress = min(1.0, max(0.0, t / duration)) if duration > 0 else 0
        pan_strength = 0.06
        dx, dy = 0, 0
        
        if kb_pan == "left" or (kb_pan == "auto" and scene_num % 4 == 1):
            dx = -pan_strength * progress
        elif kb_pan == "right" or (kb_pan == "auto" and scene_num % 4 == 2):
            dx = pan_strength * progress
        elif kb_pan == "up" or (kb_pan == "auto" and scene_num % 4 == 3):
            dy = -pan_strength * progress
        elif kb_pan == "down" or (kb_pan == "auto" and scene_num % 4 == 0):
            dy = pan_strength * progress
        
        return (int(w * dx), int(h * dy))
    
    bg = mpe.ColorClip(size=resolution, color=(0, 0, 0), duration=duration)
    zclip = zclip.set_position(pos_func)
    return mpe.CompositeVideoClip([bg, zclip]).set_duration(duration)

def _format_srt_time(seconds: float) -> str:
    """
    Convert seconds (float) to SRT timestamp: HH:MM:SS,mmm
    """
    if seconds < 0:
        seconds = 0
    total_ms = int(round(seconds * 1000))
    ms = total_ms % 1000
    total_seconds = total_ms // 1000
    s = total_seconds % 60
    total_minutes = total_seconds // 60
    m = total_minutes % 60
    h = total_minutes // 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _split_into_lines(text: str, max_len: int = 42) -> List[str]:
    """
    Soft-wrap long subtitle text into multiple lines (<= max_len chars)
    without breaking words.
    """
    words = text.strip().split()
    if not words:
        return []

    lines = []
    current = []

    for w in words:
        candidate = (" ".join(current + [w])).strip()
        if len(candidate) <= max_len:
            current.append(w)
        else:
            if current:
                lines.append(" ".join(current))
            current = [w]

    if current:
        lines.append(" ".join(current))

    return lines

def _clean_narration_for_subtitles(raw: str) -> str:
    """
    Strip headings / metadata from narration markdown and return only
    the spoken text for subtitles.
    """
    if not raw:
        return ""

    text = raw.replace("\r\n", "\n")

    # 1) Try to grab only the "Narration Text" section
    m = re.search(
        r"##\s*Narration\s*Text\s*(.*?)(?:^=+|^##\s*Original Scene Prompt|^##\s*Narrative Context|\Z)",
        text,
        flags=re.IGNORECASE | re.DOTALL | re.MULTILINE,
    )
    if m:
        section = m.group(1).strip()
    else:
        # Fallback: drop obvious metadata lines
        lines = []
        for line in text.split("\n"):
            stripped = line.strip()

            # Skip headings and meta
            if stripped.startswith("#"):
                continue
            if stripped.lower().startswith("original scene prompt"):
                continue
            if stripped.lower().startswith("narrative context"):
                continue
            if set(stripped) <= {"=", "-"} and len(stripped) >= 3:
                # ========, ----, etc
                continue

            lines.append(stripped)

        section = "\n".join(lines).strip()

    # Remove basic markdown formatting (**bold**, *italic*)
    section = re.sub(r"\*\*(.*?)\*\*", r"\1", section)
    section = re.sub(r"\*(.*?)\*", r"\1", section)

    # Collapse multiple blank lines
    section = re.sub(r"\n{2,}", "\n", section)

    return section.strip()

def _load_scene_narrations(title: str, num_scenes: int) -> Optional[List[str]]:
    """
    Load per-scene narration from:
        data/narration/{title}/scene_{i}_narration.txt

    Returns list of length num_scenes (missing files -> empty string),
    or None if folder doesn't exist / nothing readable.
    """
    base_dir = os.path.dirname(os.path.abspath(__file__))
    narr_dir = os.path.join(base_dir, "data", "narration", title)

    if not os.path.isdir(narr_dir):
        return None

    narrations: List[str] = []

    for i in range(1, num_scenes + 1):
        txt_path = os.path.join(narr_dir, f"scene_{i}_narration.txt")
        if os.path.exists(txt_path):
            try:
                with open(txt_path, "r", encoding="utf-8") as f:
                    raw = f.read()
                    narrations.append(_clean_narration_for_subtitles(raw))
            except Exception:
                narrations.append("")
        else:
            narrations.append("")

    # If literally everything is empty, treat as missing
    if all(not n for n in narrations):
        return None

    return narrations


def generate_subtitles_srt(
    srt_path: str,
    timings: List[Dict[str, Any]],
    narrations: List[str],
) -> Optional[str]:
    """
    Generate an SRT file aligned with scene timings.

    - timings: list of dicts with keys "scene", "start", "end"
    - narrations: list where narrations[scene_index-1] is the text
    """
    if not timings or not narrations:
        return None

    # Sort timings by start time just to be safe
    timings_sorted = sorted(timings, key=lambda t: t.get("start", 0.0))

    lines: List[str] = []
    block_index = 1

    for t in timings_sorted:
        scene_num = t.get("scene")
        if not isinstance(scene_num, int):
            continue

        # Match narration to scene number (1-based index)
        if scene_num < 1 or scene_num > len(narrations):
            text = ""
        else:
            text = (narrations[scene_num - 1] or "").strip()

        if not text:
            # If no narration for this scene, skip subtitle block
            continue

        start = float(t.get("start", 0.0))
        end = float(t.get("end", start))

        start_str = _format_srt_time(start)
        end_str = _format_srt_time(end)

        # Try to make subtitles wide and limited to 3 lines max
        max_lines = 3
        best_lines = None

        for width in [90, 100, 110, 120]:  # gradually increase allowed width
            test_lines = _split_into_lines(text, max_len=width)
            
            if len(test_lines) <= max_lines:
                best_lines = test_lines
                break

        # If still too many lines, fallback but keep full sentence structure
        if best_lines is None:
            best_lines = _split_into_lines(text, max_len=120)[:max_lines]

        wrapped_lines = best_lines

        # Subtitle styling (smaller font + clean overlay)
        styled_lines = [
            f"<font size='28' face='Arial' color='#FFFFFF' outline='2' outline-color='#000000'>{line}</font>"
            for line in wrapped_lines
        ]

        block = [
            str(block_index),
            f"{start_str} --> {end_str}",
            *styled_lines,
            "",
        ]

        lines.extend(block)
        block_index += 1

    if block_index == 1:
        # No usable subtitles
        return None

    os.makedirs(os.path.dirname(srt_path), exist_ok=True)

    with open(srt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    return srt_path


# -------------------------------------------------
# 🎥 Main video build function
# -------------------------------------------------
def build_video(
    images: List[str],
    scene_audio: Dict[str, str],
    out_dir: str,
    title: str,
    fps: int = 30,
    resolution: Tuple[int, int] = (1920, 1080),
    crossfade_sec: float = 0.3,
    min_scene_seconds: float = 2.0,
    head_pad: float = 0.15,
    tail_pad: float = 0.15,
    bg_music_path: Optional[str] = None,
    bg_music_volume: float = 0.08,
    ken_burns: bool = True,
    kb_zoom_start: float = 1.05,
    kb_zoom_end: float = 1.15,
    kb_pan: str = "auto"
) -> Dict[str, Any]:
    """Build a complete video from images and audio files."""
    
    if not MOVIEPY_AVAILABLE:
        raise ImportError("❌ MoviePy is required. Install with: pip install moviepy")
    
    if not images:
        raise ValueError("❌ No images provided")
    
    _ensure_dir(out_dir)
    safe_title = title.replace('/', '_').replace('\\', '_')
    video_path = os.path.join(out_dir, f"{safe_title}.mp4")

    # NEW: subtitles-related
    subtitles_path: Optional[str] = None
    narrations = _load_scene_narrations(title, len(images))

    timings = []
    current_start = 0.0
    video_clips = []
    audio_tracks = []
    
    print("🎞 Building video with MoviePy...")
    print(f"   Processing {len(images)} scenes...")
    
    # Create video clips with timing for CompositeVideoClip
    for idx, img_path in enumerate(images):
        scene_num = idx + 1
        scene_key = f"scene_{scene_num}"
        audio_path = scene_audio.get(scene_key)
        
        if not os.path.exists(img_path):
            print(f"⚠️ Image not found: {img_path}, skipping scene {scene_num}")
            continue
        
        duration = _estimate_scene_duration(audio_path, min_scene_seconds, head_pad, tail_pad)
        
        try:
            # Create base image clip
            if MOVIEPY_VERSION == 2:
                img_clip = ImageClip(img_path, duration=duration)
                img_clip = img_clip.resized(resolution)
                
                # Apply Ken Burns
                if ken_burns:
                    img_clip = _apply_ken_burns_v2(img_clip, duration, scene_num, kb_zoom_start, kb_zoom_end, kb_pan, resolution)
                
                # Set start time for this clip
                img_clip = img_clip.with_start(current_start)
                
                # Apply crossfade using vfx for MoviePy 2.x
                if crossfade_sec > 0 and len(video_clips) > 0:
                    img_clip = img_clip.with_effects([vfx.CrossFadeIn(crossfade_sec)])
            else:
                img_clip = mpe.ImageClip(img_path).set_duration(duration)
                img_clip = img_clip.resize(resolution)
                
                if ken_burns:
                    img_clip = _apply_ken_burns_v1(img_clip, duration, scene_num, kb_zoom_start, kb_zoom_end, kb_pan, resolution)
                
                img_clip = img_clip.set_start(current_start)
                
                if crossfade_sec > 0 and len(video_clips) > 0:
                    img_clip = img_clip.crossfadein(crossfade_sec)
            
            video_clips.append(img_clip)
            
            # Add audio
            if audio_path and os.path.exists(audio_path):
                try:
                    if MOVIEPY_VERSION == 2:
                        narr = AudioFileClip(audio_path)
                        narr = narr.with_start(current_start)
                    else:
                        narr = mpe.AudioFileClip(audio_path)
                        narr = narr.audio_fadein(head_pad).audio_fadeout(tail_pad)
                        narr = narr.set_start(current_start)
                    
                    audio_tracks.append(narr)
                except Exception as e:
                    print(f"⚠️ Could not load audio for scene {scene_num}: {e}")
            
            timings.append({
                "scene": scene_num,
                "start": current_start,
                "end": current_start + duration,
                "duration": duration,
                "image": img_path,
                "audio": audio_path if audio_path and os.path.exists(audio_path) else None
            })
            
            # Update start time (with crossfade overlap)
            current_start += duration - (crossfade_sec if crossfade_sec > 0 and len(video_clips) > 1 else 0)
            
            print(f"   ✓ Scene {scene_num} processed ({duration:.1f}s)")
            
        except Exception as e:
            print(f"⚠️ Error processing scene {scene_num}: {e}")
            import traceback
            traceback.print_exc()
            continue
    
    if not video_clips:
        raise ValueError("❌ No valid clips were created")
    
    # Combine clips using CompositeVideoClip for proper crossfade
    print(f"   Combining {len(video_clips)} video clips...")
    if MOVIEPY_VERSION == 2:
        final_video = CompositeVideoClip(video_clips)
    else:
        final_video = mpe.CompositeVideoClip(video_clips)
    
    print(f"✅ Combined {len(video_clips)} video scenes")
    
    # Combine audio
    if audio_tracks:
        print(f"   Processing {len(audio_tracks)} audio tracks...")
        
        if MOVIEPY_VERSION == 2:
            base_audio = CompositeAudioClip(audio_tracks)
        else:
            base_audio = mpe.CompositeAudioClip(audio_tracks)
        
        # Add background music
        if bg_music_path and os.path.exists(bg_music_path):
            try:
                if MOVIEPY_VERSION == 2:
                    music = AudioFileClip(bg_music_path)
                    music = music.with_volume_scaled(bg_music_volume)
                    music = music.with_duration(final_video.duration)
                    final_audio = CompositeAudioClip([base_audio, music])
                else:
                    music = mpe.AudioFileClip(bg_music_path).volumex(bg_music_volume)
                    music = music.set_duration(final_video.duration)
                    final_audio = mpe.CompositeAudioClip([base_audio, music])
                
                print("🎵 Added background music")
            except Exception as e:
                print(f"⚠️ Could not add background music: {e}")
                final_audio = base_audio
        else:
            final_audio = base_audio
        
        if MOVIEPY_VERSION == 2:
            final_video = final_video.with_audio(final_audio)
        else:
            final_video = final_video.set_audio(final_audio)
    else:
        print("⚠️ No audio tracks found, creating silent video")
    
    # Write video
    print(f"🧾 Writing final video to {video_path}")
    print(f"   This may take a while...")
    
    try:
        final_video.write_videofile(
            video_path,
            fps=fps,
            codec="libx264",
            audio_codec="aac",
            threads=4,
            preset='medium',
            temp_audiofile=os.path.join(out_dir, "temp-audio.m4a"),
            remove_temp=True,
            logger='bar'
        )
    except Exception as e:
        # Cleanup on failure
        for clip in video_clips:
            try:
                clip.close()
            except:
                pass
        try:
            final_video.close()
        except:
            pass
        raise Exception(f"❌ Failed to write video: {e}")
    
    # Cleanup
    print("🧹 Cleaning up resources...")
    for clip in video_clips:
        try:
            clip.close()
        except:
            pass
    try:
        final_video.close()
    except:
        pass

    # NEW: Generate subtitles (does NOT break video even if it fails)
    try:
        if narrations:
            subtitles_path = os.path.join(out_dir, f"{safe_title}.srt")
            subtitles_path = generate_subtitles_srt(subtitles_path, timings, narrations)
        else:
            subtitles_path = None
    except Exception as e:
        print(f"⚠️ Failed to generate subtitles: {e}")
        subtitles_path = None
    
    print("🎉 Video generation complete:")
    print(f"   • Output: {video_path}")
    print(f"   • Scenes: {len(video_clips)}")
    print(f"   • Duration: {current_start:.1f}s")
    print(f"   • Resolution: {resolution[0]}x{resolution[1]}")
    print(f"   • FPS: {fps}")
    if subtitles_path:
        print(f"   • Subtitles: {subtitles_path}")
    else:
        print("   • Subtitles: not generated")

    return {
        "video_path": video_path,
        "timings": timings,
        "duration": current_start,
        "subtitles_path": subtitles_path,
    }
