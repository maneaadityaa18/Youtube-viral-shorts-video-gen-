
from flask import Flask, request, jsonify, send_file, after_this_request, g
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_cors import CORS
from flasgger import Swagger
from flasgger import swag_from
from yt_dlp import YoutubeDL
import os
import re
import logging
from dotenv import load_dotenv
from datetime import datetime
import shutil
import traceback
from generator import ViralShortsGenerator
import concurrent.futures
from uuid import uuid4
from pathlib import Path
import json

load_dotenv(dotenv_path=Path(__file__).resolve().parent / '.env')

app = Flask(__name__)

# Configuration
app.config.update({
    'MAX_CONTENT_LENGTH': 50 * 1024 * 1024,
    'RATELIMIT_STORAGE_URL': os.getenv('REDIS_URL', 'memory://'),
    'SWAGGER': {
        'title': 'Viral Shorts Generator API',
        'uiversion': 3,
        'specs_route': '/docs/'
    },
    'OUTPUT_DIR': os.path.join(os.getcwd(), 'output'),
    'TEMP_DIR': os.path.join(os.getcwd(), 'temp'),
    'MAX_WORKERS': 8,  # Increased for multi-processing
    'MAX_RETRIES': 3,
    'MAX_CLIP_DURATION': 65,
    'MIN_CLIP_DURATION': 30,
    'MULTI_CLIP_RULES': {  # Your exact requirements
        300: (3, 4),      # 5 min → 3-4 clips
        600: (8, 12),     # 10 min → 8-12 clips
        1200: (18, 18)    # 20 min → 18 clips
    }
})

# Logging setup
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s: %(message)s [%(filename)s:%(lineno)d]',
    handlers=[
        logging.FileHandler('api.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Security and CORS
CORS(app, resources={
    r"/*": {"origins": os.getenv('ALLOWED_ORIGINS', '*').split(',')}
})

@app.after_request
def add_security_headers(response):
    headers = {
        'X-Content-Type-Options': 'nosniff',
        'X-Frame-Options': 'DENY',
        'Content-Security-Policy': "default-src 'self'",
        'Strict-Transport-Security': 'max-age=63072000; includeSubDomains; preload'
    }
    response.headers.update(headers)
    return response

limiter = Limiter(
    app=app,
    key_func=get_remote_address,
    default_limits=["200 per day", "50 per hour"],
    storage_uri=app.config['RATELIMIT_STORAGE_URL']
)

Swagger(app)

# Initialize generator
try:
    os.makedirs(app.config['TEMP_DIR'], exist_ok=True)
    os.makedirs(app.config['OUTPUT_DIR'], exist_ok=True)
    generator = ViralShortsGenerator(
        multi_clip_rules=app.config['MULTI_CLIP_RULES'],
        max_workers=app.config['MAX_WORKERS']
    )
    logger.info("ViralShortsGenerator initialized successfully")
except Exception as e:
    logger.critical(f"Failed to initialize ViralShortsGenerator: {e}")
    raise

def _process_single_clip(clip_data: dict, output_dir: str, quality: str) -> dict:
    """Optimized clip processing with URL validation"""
    if not clip_data.get('url'):
        return {
            'status': 'error',
            'message': 'Missing video URL in clip data please check it again and re-enter '
        }

    for attempt in range(app.config['MAX_RETRIES']):
        try:
            final_path = os.path.join(output_dir, clip_data['filename'])
            
            ydl_opts = {
                'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
                'outtmpl': final_path,
                'external_downloader': 'ffmpeg',
                'external_downloader_args': [
                    '-ss', str(clip_data['start']),
                    '-to', str(clip_data['end']),
                    '-c:v', 'libx264',
                    '-preset', 'ultrafast',
                    '-movflags', '+faststart',
                    '-vf', 'scale=-2:1080,crop=ih*9/16:ih',
                    '-c:a', 'aac',
                    '-b:a', '128k'
                ],
                'quiet': True,
                'no_warnings': True,
                'socket_timeout': 30,
                'retries': 3
            }

            with YoutubeDL(ydl_opts) as ydl:
                ydl.download([clip_data['url']])

            if not os.path.exists(final_path) or os.path.getsize(final_path) == 0:
                raise RuntimeError("Output file was not created or is empty")

            return {
                'status': 'success',
                'path': final_path,
                'file_size': f"{os.path.getsize(final_path)/(1024*1024):.1f}MB",
                'duration': clip_data['end'] - clip_data['start']
            }

        except Exception as e:
            logger.error(f"Attempt {attempt + 1} failed: {str(e)}")
            if 'final_path' in locals() and os.path.exists(final_path):
                try:
                    os.remove(final_path)
                except:
                    pass
            if attempt == app.config['MAX_RETRIES'] - 1:
                return {
                    'status': 'error',
                    'message': str(e)
                }

@app.before_request
def assign_request_id():
    request.id = uuid4().hex
    g.request_id = request.id

@app.route('/api/generate', methods=['POST'])
@limiter.limit("5 per minute")
@swag_from({
    'tags': ['Viral Shorts Generator'],
    'parameters': [{
        'name': 'body',
        'in': 'body',
        'schema': {
            'type': 'object',
            'properties': {
                'url': {'type': 'string', 'example': 'https://youtu.be/dQw4w9WgXcQ'},
                'format': {'type': 'string', 'enum': ['shorts', 'audio', 'full', 'multi'], 'example': 'multi'},
                'quality': {'type': 'string', 'enum': ['720p', '1080p'], 'example': '720p'},
                'max_clips': {'type': ['integer', 'string'], 'example': 'auto'}
            },
            'required': ['url']
        }
    }],
    'responses': {
        200: {'description': 'Successfully generated clips'},
        400: {'description': 'Invalid input'},
        403: {'description': 'Forbidden'},
        500: {'description': 'Server error'}
    }
})
def generate_short():
    try:
        api_key = request.headers.get('X-API-KEY')
        if api_key != os.getenv('API_KEY'):
            logger.warning(f"Invalid API key attempt: {api_key}")
            return jsonify({"error": "Invalid API Key"}), 403

        data = request.get_json()
        if not data or 'url' not in data:
            return jsonify({"error": "Missing URL parameter"}), 400
        
        url = data['url'].strip()
        if not re.match(r'^(https?://)?(www\.)?(youtube\.com|youtu\.be)/.+$', url):
            return jsonify({"error": "Invalid YouTube URL"}), 400

        fmt = data.get("format", "shorts")
        qual = data.get("quality", "720p")
        max_clips = data.get("max_clips", "auto" if fmt == "multi" else 1)

        shutil.rmtree(app.config['TEMP_DIR'], ignore_errors=True)
        os.makedirs(app.config['TEMP_DIR'], exist_ok=True)

        logger.info(f"Starting generation for {url} (format: {fmt}, quality: {qual})")

        result = generator.generate(url, fmt, qual, max_clips=max_clips)
        if result["status"] != "success":
            logger.error(f"Generation failed: {result.get('message')}")
            return jsonify(result), 400

        if fmt == "multi":
            return _handle_multi_clips(result)
        return _handle_single_format(result)

    except Exception as e:
        logger.error(f"Generation failed: {str(e)}\n{traceback.format_exc()}")
        return jsonify({
            "status": "error",
            "message": "Internal server error" if app.config.get('ENV') == 'production' else str(e),
            "request_id": g.get('request_id', '')
        }), 500

def _handle_multi_clips(result: dict) -> jsonify:
    try:
        if not result.get("clips"):
            return jsonify({
                "status": "error",
                "message": "there is No clips available for processing",
                "video_duration": result.get('video_duration', 0),
                "request_id": g.get('request_id', '')
            }), 400

        futures = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=app.config['MAX_WORKERS']) as executor:
            for idx, clip in enumerate(result["clips"]):
                futures[executor.submit(
                    _process_single_clip,
                    {
                        'url': result['source_url'],
                        'start': clip['start'],
                        'end': clip['end'],
                        'filename': os.path.basename(clip['path'])
                    },
                    app.config['OUTPUT_DIR'],
                    result.get('quality', '720p')
                )] = idx

            clips_info = []
            errors = []
            for future in concurrent.futures.as_completed(futures):
                idx = futures[future]
                clip_result = future.result()
                if clip_result['status'] == 'success':
                    original_clip = result["clips"][idx]
                    clips_info.append({
                        "download_url": f"/api/download/{os.path.basename(clip_result['path'])}",
                        "start": original_clip['start'],
                        "end": original_clip['end'],
                        "duration": clip_result['duration'],
                        "score": original_clip.get('score', 0),
                        "context": original_clip.get('context', ''),
                        "file_size": clip_result['file_size']
                    })
                else:
                    errors.append({
                        "clip": idx + 1,
                        "error": clip_result['message'],
                        "start": result["clips"][idx]['start'],
                        "end": result["clips"][idx]['end']
                    })

        response = {
            "status": "success" if clips_info else "error",
            "clips": clips_info,
            "total_clips": len(clips_info),
            "video_duration": result.get('video_duration', 0),
            "processing_time": datetime.now().isoformat(),
            "request_id": g.get('request_id', '')
        }

        if errors:
            response["errors"] = errors
            logger.warning(f"Completed with {len(errors)} errors")
            if not clips_info:
                response["status"] = "error"

        return jsonify(response)

    except Exception as e:
        logger.error(f"Multi-clip processing failed: {str(e)}\n{traceback.format_exc()}")
        return jsonify({
            "status": "error",
            "message": "Failed to process clips",
            "error": str(e),
            "video_duration": result.get('video_duration', 0),
            "request_id": g.get('request_id', '')
        }), 500

def _handle_single_format(result: dict) -> send_file:
    file_path = result.get("path", result["clips"][0]["path"] if "clips" in result else None)
    if not file_path or not os.path.exists(file_path):
        logger.error("Output file is not found")
        return jsonify({
            "status": "error",
            "message": "File not found",
            "request_id": g.get('request_id', '')
        }), 404

    @after_this_request
    def cleanup(response):
        try:
            os.remove(file_path)
        except Exception as e:
            logger.warning(f"Sorry! failed to clean the file: {str(e)}")
        return response

    response = send_file(
        file_path,
        as_attachment=True,
        download_name=os.path.basename(file_path)
    )

    response.headers.extend({
        'X-Metadata-Duration': str(result.get('duration', 0)),
        'X-Metadata-Size': f"{os.path.getsize(file_path)/(1024*1024):.1f}MB",
        'X-Request-ID': g.get('request_id', '')
    })

    return response                             

@app.route('/api/download/<filename>', methods=['GET'])
@limiter.limit("10 per minute")
def download_clip(filename):
    try:
        if not re.match(r'^[a-zA-Z0-9_\-\.]+$', filename):
            return jsonify({"error": "Invalid filename"}), 400

        file_path = os.path.join(app.config['OUTPUT_DIR'], filename)
        if not os.path.exists(file_path):
            return jsonify({"error": "File not found"}), 404

        return send_file(file_path, as_attachment=True)
    except Exception as e:
        logger.error(f"Download failed: {str(e)}")
        return jsonify({"error": "Download error"}), 500

@app.route('/health', methods=['GET'])
def health_check():
    return jsonify({
        "status": "healthy",
        "version": "1.0.0",
        "services": {
            "generator": "operational" if generator else "down",
            "storage": "operational" if os.path.exists(app.config['OUTPUT_DIR']) else "down",
            "rate_limiter": "operational"
        },
        "timestamp": datetime.now().isoformat()
    })

if __name__ == '__main__':
    logger.info("Starting Viral Shorts Generator API")
    logger.info(f"Output directory: {app.config['OUTPUT_DIR']}")
    logger.info(f"Temp directory: {app.config['TEMP_DIR']}")
    logger.info(f"Max workers: {app.config['MAX_WORKERS']}")
    
    app.run(
        host=os.getenv('FLASK_HOST', '0.0.0.0'),
        port=int(os.getenv('FLASK_PORT', 5000)),
        debug=os.getenv('FLASK_DEBUG', 'false').lower() == 'true'
    )
