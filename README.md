# Visual Engine Backend - README

## Overview

Visual Engine is a powerful backend API for AI-powered image generation and editing using Google's Gemini AI. It provides a comprehensive credit-based system for managing user access to image generation features.

## Features

- 🔐 **User Authentication** - JWT-based authentication with API key generation
- 🎨 **Image Generation** - Generate images from text prompts
- ✏️ **Image Editing** - Edit existing images with AI-powered transformations
- 💬 **Text Generation** - AI chatbot text responses
- 💳 **Credit System** - Granular credit tracking and deduction
- 📊 **Usage Analytics** - Track user usage and billing
- 🔄 **Custom Aspect Ratios** - Support for multiple aspect ratios with automatic mapping

## Quick Start

### Prerequisites

- Python 3.8+
- MongoDB
- Google Gemini API Key
- Digital Ocean Spaces (or S3-compatible storage)

### Installation

1. Clone the repository:
   ```bash
   cd d:\regenerator-be\Visual-Engine-BE
   ```

2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

3. Configure environment variables (see `.env` file):
   ```
   GOOGLE_API_KEY=your_gemini_api_key
   MONGODB_URL=your_mongodb_connection_string
   DO_ACCESS_KEY_ID=your_spaces_access_key
   DO_SECRET_KEY=your_spaces_secret_key
   ENDPOINT=https://sfo3.digitaloceanspaces.com
   SPACENAME=your_bucket_name
   JWT_SECRET=your_jwt_secret
   ```

4. Run the server:
   ```bash
   uvicorn main:app --host 0.0.0.0 --port 8000 --reload
   ```

5. Access the API at: `http://localhost:8000`

## API Endpoints

### Authentication
- `POST /api/users/register` - Register new user
- `POST /api/users/login` - Login existing user
- `POST /api/users/sync` - Sync user and get API key

### Credit Tracking
- `GET /api/users/points/used` - Get credits used
- `GET /api/users/points/total` - Get total credits assigned
- `GET /api/users/usage` - Get detailed usage statistics

### Image Generation
- `POST /api/generate/prompt` - Generate image from prompt (4-7 credits)
- `POST /api/generate/edit` - Edit image with prompt (6-9 credits)  
- `POST /api/generate/image-editor` - Open interactive image editor with FAL layering (5 credits)
- `POST /api/generate/export-edited-scene` - Export edited scene from image editor (free)

**Frontend Features:**
- **Auto Layer Editor Prompt** - After image generation/editing, users are automatically prompted to decompose images into editable layers
- **Seamless Workflow** - One-click transition from generation → layer editing → export

### Widget Generation
- `POST /api/widget/generate` - Generate widget from prompt (8-10 credits, 10 if image provided)
- `POST /api/widget/edit` - Edit existing widget (10 credits)

### Text Generation
- `POST /api/generate/text` - Generate text response (1 credit)

## Credit System

| Operation | Base Credits | HD Modifier | 1080p Modifier |
|-----------|--------------|-------------|----------------|
| Prompt Only | 4 | +2 | +1 |
| Image + Prompt | 6 | +2 | +1 |
| Text Generation | 1 | - | - |

## Documentation

- **[TESTING_GUIDE.md](./TESTING_GUIDE.md)** - Comprehensive testing guide with cURL, Postman, and Python examples
- **[API_PAYLOADS.md](./API_PAYLOADS.md)** - Complete API payload reference with all request/response examples

## Testing

Run the automated test suite:
```bash
python test_api.py
```

Or test individual endpoints using the examples in `TESTING_GUIDE.md`.

## Frontend Integration

1. **User Login** - Get Bearer token from `/api/users/login`
2. **Sync User** - Call `/api/users/sync` with Bearer token to get API key
3. **Use API Key** - Use `X-API-Key` header for all image/text generation requests
4. **Track Credits** - Monitor credit usage with `/api/users/points/*` endpoints

See `API_PAYLOADS.md` for complete frontend integration examples.

## Architecture

```
Visual Engine Backend
├── main.py              # FastAPI application and endpoints
├── auth.py              # Authentication and user management
├── models.py            # Pydantic models for request/response
├── plan_schema.py       # Pricing plan schemas
├── .env                 # Environment configuration
├── TESTING_GUIDE.md     # Testing documentation
├── API_PAYLOADS.md      # API reference
└── test_api.py          # Automated test suite
```

## Environment Variables

| Variable | Description | Required |
|----------|-------------|----------|
| `GOOGLE_API_KEY` | Google Gemini API key | Yes |
| `MONGODB_URL` | MongoDB connection string | Yes |
| `DB_NAME` | MongoDB database name | Yes |
| `JWT_SECRET` | Secret key for JWT tokens | Yes |
| `DO_ACCESS_KEY_ID` | Digital Ocean Spaces access key | Yes |
| `DO_SECRET_KEY` | Digital Ocean Spaces secret key | Yes |
| `ENDPOINT` | Spaces endpoint URL | Yes |
| `SPACENAME` | Spaces bucket name | Yes |
| `SMTP_SERVER` | SMTP server for emails | No |
| `SMTP_PORT` | SMTP port | No |
| `SENDER_EMAIL` | Email sender address | No |
| `SENDER_PASSWORD` | Email sender password | No |

## Supported Aspect Ratios

- `1:1` - Square
- `16:9` - Landscape (widescreen)
- `9:16` - Portrait (mobile)
- `4:3` - Landscape (standard)
- `3:4` - Portrait (standard)
- `3:2` - Landscape (photo)
- `2:3` - Portrait (photo)

Custom ratios like `4:5`, `5:4`, `21:9`, `9:21` are automatically mapped to the nearest supported ratio.

## Error Handling

- `401` - Invalid or missing authentication
- `429` - Insufficient credits
- `500` - Server error (Gemini API, storage, database)

## Contributing

This is a production backend. Please test thoroughly before making changes.

## License

Proprietary - All rights reserved

## Support

For issues or questions, refer to:
- `TESTING_GUIDE.md` for testing help
- `API_PAYLOADS.md` for API documentation
- Server logs for debugging

---

**Built with ❤️ using FastAPI, Google Gemini AI, and MongoDB**
