
import logging
import os
import torch
import whisper
import numpy as np
from yt_dlp import YoutubeDL
import ffmpeg
from datetime import datetime
import traceback
import random
import re
import shutil
from scipy.io import wavfile
from scipy.signal import spectrogram
import subprocess
import concurrent.futures
from typing import Dict, List, Any, Tuple, Union, Optional
from dataclasses import dataclass
import math

logger = logging.getLogger(__name__)

@dataclass
class ClipSegment:
    start: float
    end: float
    score: float
    context: str

class ViralShortsGenerator:
    def __init__(self, multi_clip_rules: Dict[int, Tuple[int, int]] = None, max_workers: int = 4):
        self.temp_dir = os.path.join(os.getcwd(), "temp")
        self.output_dir = os.path.join(os.getcwd(), "output")
        os.makedirs(self.temp_dir, exist_ok=True)
        os.makedirs(self.output_dir, exist_ok=True)
        
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.max_workers = max_workers
        self.multi_clip_rules = multi_clip_rules or {
            300: (3, 4),    # 5 min → 3-4 clips
            600: (8, 12),   # 10 min → 8-12 clips
            1200: (18, 18)  # 20 min → 18 clips
        }
        
        logger.info(f"Initializing in {self.device.upper()} mode with {max_workers} workers")

        # Load Whisper model optimized for speed
        self.model_size = "base.en"
        logger.info(f"Loading {self.model_size} model...")
        self.model = whisper.load_model(self.model_size).to(self.device)
        
        # Encoding profiles
        self.encoding_profiles = {
            "1080p": {
                "vcodec": "libx264",
                "crf": 23,
                "preset": "fast",
                "threads": 4,
                "audio_bitrate": "192k"
            },
            "720p": {
                "vcodec": "libx264",
                "crf": 25,
                "preset": "ultrafast",
                "threads": 4,
                "audio_bitrate": "128k"
            }
        }

        
        self.keyword_weights = {
            'surprise': 5,
            'action': 4,
            'emotional': 3,
            'romance': 2,
            'motivation': 2,
            'music': 1
        }
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=self.max_workers)

    def _calculate_clip_count(self, duration: float) -> Tuple[int, int]:
        """Calculate min and max clips based on duration rules"""
        for threshold, (min_clips, max_clips) in sorted(self.multi_clip_rules.items(), reverse=True):
            if duration >= threshold:
                return min_clips, max_clips
        return 1, 3  # Default for very short videos

    def _download_audio(self, url: str) -> str:
        """Optimized audio download with caching"""
        temp_audio = os.path.join(self.temp_dir, "audio.wav")
        
        try:
            ydl_opts = {
                'format': 'bestaudio/best',
                'outtmpl': os.path.join(self.temp_dir, 'audio.%(ext)s'),
                'postprocessors': [{
                    'key': 'FFmpegExtractAudio',
                    'preferredcodec': 'wav',
                    'preferredquality': '192',
                }],
                'postprocessor_args': ['-ar', '16000', '-ac', '1'],
                'quiet': True,
                'force_wav': True,
                'extract_audio': True,
                'noplaylist': True,
                'socket_timeout': 30,
                'retries': 5
            }
            
            with YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                if not info:
                    raise RuntimeError("Failed to extract video info")

            # Find and rename the downloaded file
            for f in os.listdir(self.temp_dir):
                if f.startswith("audio") and f.endswith((".wav", ".mp3")):
                    os.rename(os.path.join(self.temp_dir, f), temp_audio)
                    break
            
            if not os.path.exists(temp_audio) or os.path.getsize(temp_audio) == 0:
                raise RuntimeError("Audio file was not created or is empty")

            return temp_audio

        except Exception as e:
            logger.error(f"Audio download failed: {e}")
            raise RuntimeError(f"Could not download audio: {str(e)}")

    def _transcribe_audio(self, audio_path: str) -> Dict[str, Any]:
        """Fast transcription with optimized settings"""
        try:
            audio = whisper.load_audio(audio_path)
            result = self.model.transcribe(
                audio,
                language='en',
                fp16=(self.device == "cuda"),
                verbose=None  # Disable progress messages
            )
            logger.info(f"Transcription completed with {len(result['segments'])} segments")
            return result
        except Exception as e:
            logger.error(f"Transcription failed: {str(e)}")
            raise RuntimeError(f"Transcription failed: {str(e)}")

    def _find_interesting_segments(self, segments: List[Dict[str, Any]], duration: float) -> List[ClipSegment]:
        """Find both keyword and audio energy segments"""
        keyword_segments = self._find_by_keywords(segments)
        audio_segments = self._find_by_audio_energy(duration)
        
        # Combine and deduplicate segments
        combined = []
        seen = set()
        
        for seg in sorted(keyword_segments + audio_segments, key=lambda x: -x[2]):
            key = (round(seg[0], 1), round(seg[1], 1))
            if key not in seen:
                combined.append(ClipSegment(
                    start=seg[0],
                    end=seg[1],
                    score=seg[2],
                    context=seg[3]
                ))
                seen.add(key)
        
        return combined

    def _find_by_keywords(self, segments: List[Dict[str, Any]]) -> List[Tuple[float, float, float, str]]:
        KEYWORD_GROUPS = {
            'surprise': ['wow', 'omg', 'unbelievable', 'crazy', 'holy', 'no way'],
            'action': ['look', 'watch', 'see', 'check this out', 'observe'],
            'emotional': ['amazing', 'awesome', 'insane', 'epic', 'incredible'],
            'romance': ['love', 'heart', 'romantic', 'forever', 'together'],
            'motivation': ['rise', 'stronger', 'champion', 'believe', 'never give up'],
            'music': ['drop', 'beat', 'chorus', 'hook', 'verse', 'bridge']
        }

        scored = []
        for seg in segments:
            text = seg['text'].lower()
            score = 0

            # Keyword scoring
            for group, words in KEYWORD_GROUPS.items():
                if any(re.search(rf'\b{w}\b', text) for w in words):
                    score += self.keyword_weights.get(group, 1)

            # Punctuation scoring
            score += text.count('!') * 0.5
            score += text.count('?') * 0.3

            # Duration scoring
            seg_length = seg['end'] - seg['start']
            if 20 <= seg_length <= 55:
                score += 2
            elif seg_length > 10:
                score += 1

            if score >= 2.5:  # Minimum threshold
                scored.append((seg['start'], seg['end'], score, text))

        return scored

    def _find_by_audio_energy(self, duration: float) -> List[Tuple[float, float, float, str]]:
        audio_file = os.path.join(self.temp_dir, "audio.wav")
        if not os.path.exists(audio_file):
            return []

        try:
            sr, data = wavfile.read(audio_file)
            if len(data.shape) == 2:
                data = data.mean(axis=1)

            # Fast spectrogram with reduced resolution
            f, t, Sxx = spectrogram(data, fs=sr, nperseg=512)
            energy = np.sum(Sxx, axis=0)
            threshold = np.percentile(energy, 85)

            # Find peaks
            peaks = []
            for i in range(1, len(energy) - 1):
                if energy[i] > threshold and energy[i] > energy[i - 1] and energy[i] > energy[i + 1]:
                    peaks.append(i)

            # Create segments around peaks
            segments = []
            for peak in peaks[:10]:  # Limit to top 10 peaks
                peak_time = t[peak]
                start = max(0, peak_time - 10)
                end = min(duration, peak_time + 10)
                segments.append((start, end, 3.5, "audio peak"))

            return segments
        except Exception as e:
            logger.error(f"Audio analysis failed: {str(e)}")
            return []

    def _select_best_clips(self, segments: List[ClipSegment], duration: float, format_type: str) -> List[ClipSegment]:
        """Select clips according to format requirements"""
        if format_type != "multi":
            # For non-multi formats, just return the top segment
            if not segments:
                return []
            best = max(segments, key=lambda x: x.score)
            return [ClipSegment(
                start=max(0, best.start - 5),
                end=min(duration, best.end + 5),
                score=best.score,
                context=best.context
            )]

        # For multi format, use the clip rules
        min_clips, max_clips = self._calculate_clip_count(duration)
        selected = []
        used_ranges = set()
        min_spacing = duration / max_clips  # Dynamic spacing based on clip count

        # Sort by score and select best candidates
        segments_sorted = sorted(segments, key=lambda x: -x.score)
        
        for segment in segments_sorted:
            if len(selected) >= max_clips:
                break
                
            # Check spacing from existing clips
            if any(abs(segment.start - s.start) < min_spacing for s in selected):
                continue
                
            selected.append(segment)
            used_ranges.add((segment.start, segment.end))

        # If we don't have enough clips, fill with evenly spaced segments
        if len(selected) < min_clips:
            needed = min_clips - len(selected)
            time_slots = np.linspace(0, duration, needed + 2)[1:-1]  # Avoid very start/end
            
            for slot in time_slots:
                if len(selected) >= min_clips:
                    break
                    
                # Find nearest unused segment
                nearest = None
                min_dist = float('inf')
                
                for seg in segments_sorted:
                    if (seg.start, seg.end) in used_ranges:
                        continue
                        
                    dist = abs(seg.start - slot)
                    if dist < min_dist:
                        min_dist = dist
                        nearest = seg
                
                if nearest:
                    selected.append(nearest)
                    used_ranges.add((nearest.start, nearest.end))

        # Final quality check and sort by time
        selected = sorted(selected[:max_clips], key=lambda x: x.start)
        
        # Log final selection
        logger.info(f"Selected {len(selected)} clips for {duration:.1f}s video:")
        for idx, clip in enumerate(selected, 1):
            logger.info(f"Clip {idx}: {clip.start:.1f}-{clip.end:.1f}s ({clip.end-clip.start:.1f}s) | Score: {clip.score:.1f} | Context: {clip.context[:30]}...")
        
        return selected

    def _process_clip_batch(self, url: str, clips: List[ClipSegment], format_type: str, quality: str) -> List[Dict[str, Any]]:
        """Process multiple clips in parallel"""
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        futures = []
        
        for i, clip in enumerate(clips):
            filename = f"{format_type}_{i+1}_{timestamp}.mp4"
            output_path = os.path.join(self.output_dir, filename)
            
            futures.append(self.executor.submit(
                self._process_single_clip,
                url, clip.start, clip.end, output_path, format_type, quality
            ))

        results = []
        for future in concurrent.futures.as_completed(futures):
            try:
                results.append(future.result())
            except Exception as e:
                logger.error(f"Clip processing failed: {str(e)}")
                results.append({
                    "status": "error",
                    "message": str(e)
                })

        return [r for r in results if r['status'] == 'success']

    def _process_single_clip(self, url: str, start: float, end: float, output_path: str, 
                           format_type: str, quality: str) -> Dict[str, Any]:
        """Optimized single clip processing"""
        temp_path = os.path.join(self.temp_dir, f"temp_{os.path.basename(output_path)}")
        try:
            # Download clip
            ydl_opts = {
                'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
                'outtmpl': temp_path,
                'external_downloader': 'ffmpeg',
                'external_downloader_args': [
                    '-ss', str(start),
                    '-to', str(end),
                    '-c:v', 'libx264',
                    '-preset', 'fast',
                    '-movflags', '+faststart'
                ],
                'quiet': True,
                'no_warnings': True,
                'socket_timeout': 15,
                'retries': 3
            }

            with YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])
            # Process video
            self._process_video(temp_path, output_path, 
                              vertical=(format_type in ["shorts", "multi"]), 
                              quality=quality)

            return {
                "status": "success",
                "path": output_path,
                "start": start,
                "end": end,
                "duration": end - start,
                "file_size": f"{os.path.getsize(output_path)/1024/1024:.1f}MB"
            }
            
        except Exception as e:
            logger.error(f"Clip processing failed: {str(e)}\n{traceback.format_exc()}")
            return {
                "status": "error",
                "message": str(e)
            }
        finally:
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except:
                    pass
        # the following function is process the video by fetching it and then crop it as per ratio of shorts
    def _process_video(self, input_path: str, output_path: str, vertical: bool = False, quality: str = "720p"):
        """
        Process the video: crop/scale for vertical if needed, encode with selected quality.
        """
        profile = self.encoding_profiles.get(quality, self.encoding_profiles["720p"])
        filters = []

        if vertical:
            # Center crop to 9:16 aspect ratio (vertical)
            filters.append(
                "crop='if(gt(a,9/16),ih*9/16,iw)':'if(gt(a,9/16),ih,iw*16/9)'"
            )
            filters.append("scale=720:1280")
        else:
            # Standard 16:9 scaling
            filters.append("scale=1280:720")

        vf = ",".join(filters)

        ffmpeg_cmd = [
            "ffmpeg", "-y", "-i", input_path,
            "-vf", vf,
            "-c:v", profile["vcodec"],
            "-crf", str(profile["crf"]),
            "-preset", profile["preset"],
            "-threads", str(profile["threads"]),
            "-c:a", "aac",
            "-b:a", profile["audio_bitrate"],
            "-movflags", "+faststart",
            output_path
        ]

        try:
            subprocess.run(ffmpeg_cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            logger.error(f"Video processing failed: {str(e)}")
            raise RuntimeError(f"Video processing failed: {str(e)}")

    def generate(self, url: str, format_type: str = "shorts", quality: str = "720p", 
                max_clips: Union[int, str] = "auto") -> Dict[str, Any]:
        try:
            # Get video info
            with YoutubeDL({'quiet': True}) as ydl:
                info = ydl.extract_info(url, download=False)
                duration = info.get('duration', 0)
                title = info.get('title', 'video').replace(' ', '_')[:50]
                source_url = info.get('webpage_url', url)

            # Handle full video format
            if format_type == "full":
                filename = f"full_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp4"
                output_path = os.path.join(self.output_dir, filename)

                ydl_opts = {
                    'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
                    'outtmpl': output_path,
                    'quiet': True
                }

                with YoutubeDL(ydl_opts) as ydl:
                    ydl.download([url])

                return {
                    "status": "success",
                    "path": output_path,
                    "duration": duration,
                    "source_url": source_url,
                    "file_size": f"{os.path.getsize(output_path)/1024/1024:.1f}MB"
                }

            # Handle audio format
            if format_type == "audio":
                filename = f"audio_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp3"
                output_path = os.path.join(self.output_dir, filename)
                audio_path = self._download_audio(url)
                
                subprocess.run([
                    'ffmpeg', '-y', '-i', audio_path,
                    '-codec:a', 'libmp3lame', '-q:a', '2',
                    output_path
                ], check=True)
                
                return {
                    "status": "success",
                    "path": output_path,
                    "duration": duration,
                    "source_url": source_url,
                    "file_size": f"{os.path.getsize(output_path)/1024/1024:.1f}MB"
                }

            # For shorts/multi formats - analyze content
            audio_path = self._download_audio(url)
            transcription = self._transcribe_audio(audio_path)
            segments = self._find_interesting_segments(transcription['segments'], duration)
            
            # Determine clip count
            if format_type == "multi":
                if isinstance(max_clips, str) and max_clips.lower() == "auto":
                    min_clips, max_clips = self._calculate_clip_count(duration)
                    num_clips = random.randint(min_clips, max_clips) if min_clips != max_clips else min_clips
                    logger.info(f"Auto-selected {num_clips} clips for {duration:.1f}s video")
                else:
                    num_clips = min(int(max_clips), 18)  # Hard cap at 18
            else:
                num_clips = 1

            # Select best clips
            selected_clips = self._select_best_clips(segments, duration, format_type)
            if not selected_clips:
                return {
                    "status": "error",
                    "message": "No interesting segments found",
                    "source_url": source_url
                }

            # Process clips in parallel
            processed_clips = self._process_clip_batch(url, selected_clips[:num_clips], format_type, quality)
            if not processed_clips:
                return {
                    "status": "error",
                    "message": "Failed to process any clips",
                    "source_url": source_url
                }

            # Prepare results
            results = []
            for clip, processed in zip(selected_clips, processed_clips):
                results.append({
                    "path": processed["path"],
                    "start": clip.start,
                    "end": clip.end,
                    "score": clip.score,
                    "context": clip.context,
                    "duration": processed["duration"],
                    "file_size": processed["file_size"]
                })

            return {
                "status": "success",
                "clips": results,
                "total_clips": len(results),
                "video_duration": duration,
                "source_url": source_url,
                "format_type": format_type
            }

        except Exception as e:
            logger.error(f"Generation failed: {str(e)}\n{traceback.format_exc()}")
            return {
                "status": "error",
                "message": str(e)
            }

    def cleanup(self):
        try:
            shutil.rmtree(self.temp_dir)
            os.makedirs(self.temp_dir, exist_ok=True)
            logger.info("Cleaned up temporary files")
        except Exception as e:
            logger.warning(f"Cleanup failed: {str(e)}")

    def __del__(self):
        if hasattr(self, 'executor'):
            self.executor.shutdown(wait=True)
