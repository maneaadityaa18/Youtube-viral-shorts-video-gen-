# 🎬 Viral Shorts Generator

Automatically extract viral-worthy short clips from YouTube videos using AI-powered moment detection. Powered by speech recognition (Whisper), audio analysis, and smart segmentation to generate engaging short-form content optimized for social media platforms like TikTok, Instagram Reels, and YouTube Shorts.

## ✨ Features

- **🎥 Multi-Format Support**
  - Single short (30-65 seconds)
  - Multiple clips (auto-calculated based on video length)
  - Full video download
  - Audio extraction (MP3)

- **🤖 AI-Powered Analysis**
  - Speech-to-text transcription using OpenAI Whisper
  - Keyword-based moment detection
  - Audio energy analysis for high-engagement sections
  - Intelligent segment scoring and selection

- **⚡ Performance Optimized**
  - Parallel processing with multi-threading
  - GPU acceleration support (CUDA)
  - Efficient video encoding (H.264)
  - Automatic quality scaling (720p/1080p)

- **🎯 Smart Clip Generation**
  - **5 min video** → 3-4 clips
  - **10 min video** → 8-12 clips
  - **20 min video** → 18 clips
  - Vertical aspect ratio (9:16) for mobile platforms

- **🔒 Production Ready**
  - Rate limiting (200/day, 50/hour)
  - CORS protection
  - Security headers (XSS, Clickjacking prevention)
  - Comprehensive error handling and logging
  - REST API with Swagger documentation

## 📋 Requirements

- Python 3.8+
- FFmpeg
- CUDA 11.0+ (optional, for GPU acceleration)
- Redis (optional, for distributed rate limiting)

## 🚀 Installation

### 1. Clone the Repository
```bash
git clone https://github.com/YOUR_USERNAME/viral-shorts-generator.git
cd viral-shorts-generator
```

### 2. Create Virtual Environment
```bash
python -m venv venv
# On Windows
venv\Scripts\activate
# On macOS/Linux
source venv/bin/activate
```

### 3. Install Dependencies
```bash
pip install -r requirements.txt
```

### 4. Install FFmpeg
**Windows (using Chocolatey):**
```bash
choco install ffmpeg
```

**macOS (using Homebrew):**
```bash
brew install ffmpeg
```

**Linux (Ubuntu/Debian):**
```bash
sudo apt-get install ffmpeg
```

### 5. Configure Environment Variables
Create a `.env` file in the project root:
```env
# OpenAI API (optional, for future enhancements)
OPENAI_API_KEY=your_api_key_here

# Flask Configuration
FLASK_ENV=production
FLASK_DEBUG=False

# Rate Limiting
REDIS_URL=memory://  # Use 'redis://localhost:6379' for Redis backend

# CORS
ALLOWED_ORIGINS=*

# Processing
MAX_WORKERS=8
MAX_RETRIES=3
```

## 📖 Usage

### Start the Server
```bash
python app.py
```

The API will be available at `http://localhost:5000`

Swagger documentation: `http://localhost:5000/docs/`

### API Endpoints

#### 1. Generate Shorts
**POST** `/api/generate`

Generate viral short clips from a YouTube video.

**Request Body:**
```json
{
  "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
  "format_type": "multi",
  "quality": "720p",
  "max_clips": "auto"
}
```

**Parameters:**
- `url` (required): YouTube video URL
- `format_type` (optional): `shorts` | `multi` | `full` | `audio` (default: `multi`)
- `quality` (optional): `720p` | `1080p` (default: `720p`)
- `max_clips` (optional): `auto` | number (default: `auto`)

**Response:**
```json
{
  "status": "success",
  "clips": [
    {
      "path": "/path/to/clip_1.mp4",
      "start": 10.5,
      "end": 65.3,
      "score": 8.5,
      "context": "amazing moment",
      "duration": 54.8,
      "file_size": "45.2MB"
    }
  ],
  "total_clips": 5,
  "video_duration": 600.0,
  "source_url": "https://www.youtube.com/watch?v=...",
  "format_type": "multi"
}
```

#### 2. Download Clip
**GET** `/api/download/<filename>`

Download a generated video clip.

**Example:**
```
GET /api/download/multi_1_20260719_120530.mp4
```

#### 3. Health Check
**GET** `/health`

Check API health status.

**Response:**
```json
{
  "status": "ok",
  "timestamp": "2026-07-19T12:05:30Z"
}
```

## 🎨 Format Types Explained

| Format | Use Case | Output |
|--------|----------|--------|
| `shorts` | Single highlight clip | 1 MP4 file (30-65s, 9:16 aspect) |
| `multi` | Best moments compilation | Multiple MP4 files, auto-detected count |
| `full` | Archive original video | 1 MP4 file (original duration, 16:9) |
| `audio` | Podcast/audio extraction | 1 MP3 file |

## 🔍 How It Works

### 1. Download & Transcribe
- Downloads best quality audio from YouTube
- Uses Whisper AI to transcribe speech to text
- Processes at 16kHz mono for optimal accuracy

### 2. Segment Analysis
- **Keyword Detection**: Identifies high-impact words
  - Surprise: "wow", "omg", "unbelievable"
  - Action: "look", "watch", "check this out"
  - Emotional: "amazing", "awesome", "epic"
  - Music: "drop", "beat", "chorus"
  
- **Audio Energy Analysis**: Detects high-energy sections
- **Scoring System**: Combines multiple signals for each moment

### 3. Smart Selection
- Deduplicates overlapping segments
- Ensures proper spacing between clips
- Respects video length rules
- Prioritizes highest-scoring moments

### 4. Video Processing
- Crops/scales to vertical (9:16) for mobile
- Encodes with efficient H.264 codec
- Adds metadata and optimizes for streaming

## 📊 Configuration Details

### Multi-Clip Rules
```python
{
    300: (3, 4),      # 5 min videos → 3-4 clips
    600: (8, 12),     # 10 min videos → 8-12 clips
    1200: (18, 18)    # 20 min videos → 18 clips
}
```

### Encoding Profiles
```
720p:  CRF=25, Fast preset, 128kb/s audio
1080p: CRF=23, Fast preset, 192kb/s audio
```

### Rate Limits
```
Default: 200 requests/day, 50 requests/hour
```

## 🛠️ Advanced Usage

### Python API
```python
from generator import ViralShortsGenerator

# Initialize
generator = ViralShortsGenerator(max_workers=8)

# Generate clips
result = generator.generate(
    url="https://www.youtube.com/watch?v=...",
    format_type="multi",
    quality="720p",
    max_clips="auto"
)

# Check result
if result['status'] == 'success':
    for clip in result['clips']:
        print(f"Clip: {clip['path']} ({clip['duration']:.1f}s)")
else:
    print(f"Error: {result['message']}")
```

### Custom Configuration
```python
from generator import ViralShortsGenerator

# Custom clip rules
custom_rules = {
    600: (5, 8),      # 10 min → 5-8 clips
    1200: (12, 15)    # 20 min → 12-15 clips
}

generator = ViralShortsGenerator(
    multi_clip_rules=custom_rules,
    max_workers=4
)
```

## 📁 Directory Structure

```
viral_shorts_generator/
├── app.py              # Flask API server
├── generator.py        # Core video processing engine
├── requirements.txt    # Python dependencies
├── .env               # Environment configuration (not in git)
├── .gitignore         # Git ignore rules
├── README.md          # This file
├── output/            # Generated video clips
├── temp/              # Temporary processing files
└── api.log            # API logs
```

## 🐛 Troubleshooting

### Issue: "FFmpeg not found"
**Solution**: Install FFmpeg and ensure it's in PATH
```bash
# Windows
ffmpeg -version  # Should show version info

# macOS/Linux
which ffmpeg
```

### Issue: "CUDA not available"
**Solution**: Falls back to CPU automatically. For GPU acceleration, install CUDA
```bash
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118
```

### Issue: "Audio transcription fails"
**Solution**: 
- Check internet connection (Whisper downloads model)
- Ensure audio quality is sufficient
- Check available disk space for model cache

### Issue: "Rate limit exceeded"
**Solution**:
- Wait 1 hour before making new requests
- Modify `default_limits` in app.py
- Use Redis backend for distributed rate limiting

## 🤝 Contributing

Contributions are welcome! Please follow these steps:

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit changes (`git commit -m 'Add amazing feature'`)
4. Push to branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

## 📝 License

This project is licensed under the MIT License - see the LICENSE file for details.

## 🙋 Support

- Issues: [GitHub Issues](https://github.com/YOUR_USERNAME/viral-shorts-generator/issues)
- Email: support@example.com
- Documentation: Check `/docs/` endpoint

## 🎯 Roadmap

- [ ] Web UI dashboard
- [ ] Batch processing API
- [ ] Custom watermark support
- [ ] Music/soundtrack overlay
- [ ] Social media auto-posting
- [ ] Analytics dashboard
- [ ] Docker containerization

## ⚖️ Disclaimer

This tool is for educational and personal use. Respect YouTube's Terms of Service and copyright laws. Always ensure you have the right to use downloaded content.

---

**Made with ❤️ for content creators connect**