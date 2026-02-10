from fastapi import (
    FastAPI, HTTPException, Depends, Header, Request, Form, File, UploadFile
)
from fastapi.responses import Response, FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
import os
from typing import Optional, List, Dict
from dotenv import load_dotenv
from google import genai
from google.genai import types
from PIL import Image
import io
from datetime import datetime
import uuid
import boto3
import base64
from botocore.config import Config
import zipfile
from auth import (
    create_user, verify_user_credentials, get_user_by_id, 
    create_access_token, verify_token, increment_user_units,
    create_password_reset_token, reset_password_by_token, 
    send_password_reset_email, user_doc_to_response,
    get_all_plans, get_user_usage_stats, get_billing_history,
    generate_monthly_bill, log_usage, verify_api_key, sync_user_with_api_key,
    calculate_image_gen_credits
)
from models import (
    UserRegister, UserLogin, ForgotPasswordRequest, ResetPasswordRequest, 
    TokenResponse, UserResponse, PlanUpgradeRequest, UserSyncRequest,
    ImageGenPromptRequest, TextGenRequest, SyncResponse, PointsResponse,
    UnifiedCreditsResponse, WidgetGenRequest, WidgetEditRequest, WidgetResponse
)
import widget_prompts
import re
import json
import time
from pathlib import Path
import requests
import logging

# Setup logging for image editing service
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Try to import fal_client for image layering
try:
    import fal_client
    FAL_CLIENT_AVAILABLE = True
except ImportError:
    FAL_CLIENT_AVAILABLE = False
    logger.warning("fal_client not installed - image layering will be unavailable")

load_dotenv()

app = FastAPI(title="Visual Engine (Gemini Powered)")

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allows all origins
    allow_credentials=True,
    allow_methods=["*"],  # Allows all methods
    allow_headers=["*"],  # Allows all headers
)
@app.get("/api/")
async def api_health():
    return {
        "status": "online",
        "service": "Visual Engine API",
        "version": "1.0.0"
    }
# Digital Ocean Spaces Configuration (matching NestJS env variable names)
# We use specific DO_ prefixes to avoid shadowing conflicts in .env
DO_SPACES_ACCESS_KEY = (os.getenv("DO_ACCESS_KEY_ID") or os.getenv("ACCESS_KEY_ID", "")).strip("'\" ")
DO_SPACES_SECRET_KEY = (os.getenv("DO_SECRET_KEY") or os.getenv("SECRET_KEY", "")).strip("'\" ")
DO_SPACES_ENDPOINT = os.getenv("ENDPOINT", "").strip("'\" ")
DO_SPACES_BUCKET_NAME = os.getenv("SPACENAME", "").strip("'\" ")

# Dependency for authentication
def get_current_user(authorization: str = Header(None), x_api_key: str = Header(None)):
    # Check X-API-Key first (preferred for and generated features)
    if x_api_key:
        user = verify_api_key(x_api_key)
        if user:
            return user
        raise HTTPException(status_code=401, detail="Invalid API Key")

    # Check Bearer token
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ")[1]
        user_id = verify_token(token)
        if user_id:
            user = get_user_by_id(user_id)
            if user:
                return user
        raise HTTPException(status_code=401, detail="Invalid token")
    
    # Admin mode - return default admin user when no authentication provided
    # This allows the frontend to work without API keys for admin use
    return {
        "_id": "admin",
        "email": "admin@visual-engine.com", 
        "maxUnits": 10000,  # Large credit pool for admin
        "units": 0,
        "is_admin": True
    }

# Initialize Gemini Client (lazy init or global if key is present)
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")

# We will init inside the function or global if key exists.
client = None
if GOOGLE_API_KEY:
    client = genai.Client(api_key=GOOGLE_API_KEY)
else:
    print("Warning: GOOGLE_API_KEY not set in .env")

# Helper function to safely resize large images
def resize_large_image(pil_image, max_pixels=89_000_000):
    """
    Resize image if it exceeds the maximum pixel limit to prevent PIL warnings
    and reduce processing time while maintaining aspect ratio.
    """
    width, height = pil_image.size
    total_pixels = width * height
    
    if total_pixels <= max_pixels:
        return pil_image
    
    # Calculate scaling factor to stay under max_pixels
    scale_factor = (max_pixels / total_pixels) ** 0.5
    new_width = int(width * scale_factor)
    new_height = int(height * scale_factor)
    
    # Resize using high-quality resampling
    resized_image = pil_image.resize((new_width, new_height), Image.Resampling.LANCZOS)
    
    logger.info(f"Resized image from {width}x{height} ({total_pixels:,} pixels) to {new_width}x{new_height} ({new_width*new_height:,} pixels)")
    return resized_image

# Initialize Digital Ocean Spaces client (matching NestJS implementation exactly)
if not DO_SPACES_ENDPOINT or not DO_SPACES_BUCKET_NAME:
    raise ValueError("ENDPOINT and SPACENAME must be set in environment variables")

if not DO_SPACES_ACCESS_KEY or not DO_SPACES_SECRET_KEY:
    raise ValueError("ACCESS_KEY_ID and SECRET_KEY must be set in environment variables")

try:
    # Clean endpoint - remove protocol if present
    endpoint_clean = DO_SPACES_ENDPOINT.replace('https://', '').replace('http://', '').strip()
    
    # Extract region from endpoint (e.g., sfo3.digitaloceanspaces.com -> sfo3)
    region = endpoint_clean.split('.')[0] if '.' in endpoint_clean else 'nyc3'
    
    # Ensure endpoint has protocol for boto3
    endpoint_url = endpoint_clean if endpoint_clean.startswith('http') else f'https://{endpoint_clean}'
    
    s3_client = boto3.client(
        's3',
        endpoint_url=endpoint_url,
        aws_access_key_id=DO_SPACES_ACCESS_KEY,
        aws_secret_access_key=DO_SPACES_SECRET_KEY,
        region_name=region,
        config=Config(
            signature_version='s3v4',
            s3={'addressing_style': 'virtual'} # Recommended for Digital Ocean
        )
    )
    print("Digital Ocean Spaces client initialized")
except Exception as e:
    print(f"Error: Failed to initialize Digital Ocean Spaces client: {e}")
    raise

def upload_widget_to_spaces(html, css, js, manifest, widget_id):
    """
    Zips the widget code and uploads it to DigitalOcean Spaces.
    Returns the public URL.
    """
    import io
    
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "a", zipfile.ZIP_DEFLATED, False) as zip_file:
        zip_file.writestr("index.html", html or "")
        zip_file.writestr("styles.css", css or "")
        zip_file.writestr("script.js", js or "")
        zip_file.writestr("manifest.json", manifest or "{}")
        
    zip_buffer.seek(0)
    
    file_name = f"widgets/{widget_id}.zip"
    
    try:
        s3_client.put_object(
            Bucket=DO_SPACES_BUCKET_NAME,
            Key=file_name,
            Body=zip_buffer,
            ACL='public-read',
            ContentType='application/zip',
            ContentDisposition=f'attachment; filename="widget_{widget_id}.zip"'
        )
        
        # Build the public URL
        endpoint_clean = DO_SPACES_ENDPOINT.replace('https://', '').replace('http://', '').strip()
        # If bucket is already in endpoint, don't duplicate it
        if endpoint_clean.startswith(f"{DO_SPACES_BUCKET_NAME}."):
            url = f"https://{endpoint_clean}/{file_name}"
        else:
            url = f"https://{DO_SPACES_BUCKET_NAME}.{endpoint_clean}/{file_name}"
        return url
    except Exception as e:
        print(f"Error uploading widget ZIP: {e}")
        return None

def validate_aspect_ratio(aspect_ratio: str) -> str:
    """
    Validate and map custom aspect ratios to Gemini-supported formats
    
    Supported by Gemini: "1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3"
    
    Args:
        aspect_ratio: String like "1:1", "16:9", etc.
        
    Returns:
        A valid Gemini aspect ratio string. Defaults to "1:1" if invalid.
    """
    valid_ratios = ["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3"]
    if aspect_ratio in valid_ratios:
        return aspect_ratio
    
    # Simple normalization/mapping if needed (e.g. "landscape" -> "16:9")
    mapping = {
        "landscape": "16:9",
        "square": "1:1",
        "portrait": "9:16",
        "mobile": "9:16",
        "desktop": "16:9"
    }
    
    return mapping.get(aspect_ratio.lower(), "1:1")

# --- Image Editing/Layering Service Integration ---

def create_template4_scene_object(image_url: str, idx: int, width: int = 1024, height: int = 512, filename: str = "") -> dict:
    """
    Create a Template4 format scene object from an image URL.
    This object can be edited/manipulated in the viewer.
    """
    return {
        "croppedSrc": "none",
        "type": "image",
        "AllowMove": "true",
        "AllowResize": "true",
        "AllowRotate": "true",
        "AlternativeImageUrls": [],
        "AlternativeImageUrlsResVersion": [],
        "DefaultImageUrl": image_url,
        "Height": height,
        "Id": f"layer-{idx}-{datetime.now().strftime('%Y%m%d%H%M%S')}",
        "ImageType": "Layer",
        "ImageExtension": "png",
        "IsGrayScale": False,
        "IsGrayscale": False,
        "IsVisible": True,
        "IsHFlipped": False,
        "IsVFlipped": False,
        "LockAspectRatio": "true",
        "Name": f"Layer {idx}",
        "PageNo": 0,
        "PdfSortOrder": idx + 1,
        "SortOrder": idx + 1,
        "RotateDegree": 0,
        "Width": width,
        "X": 0,
        "Y": 0,
        "stencilDefaultPositionTop": None,
        "stencilDefaultPositionLeft": None,
        "stencilScale": 1,
        "scaleX": 1,
        "scaleY": 1,
        "opacity": 100,
        "locked": False,
        "elementIndex": idx,
        "isSelected": False,
        "isEditableForRightPanel": True,
        "cropScaleX": 1,
        "cropScaleY": 1,
        "cropOffsetX": 0,
        "cropOffsetY": 0,
        "isCircularCrop": 0,
        "HighResV2Height": 0,
        "HighResV2Width": 0,
        "effects": {
            "brightness": {"value": 50},
            "contrast": {"value": 50},
            "saturation": {"value": 50},
            "hue": {"value": 50},
            "grayscale": {"value": 0},
            "blur": {"value": 0},
            "tint": {"value": 0, "color": "#000"},
            "vignette": {"value": 0},
            "transparency": {"value": 100}
        },
        "animation": {
            "speed": 50,
            "style": "",
            "startTime": 0,
            "duration": 0,
            "onEnter": False,
            "onExit": False,
            "distance": 50
        },
        "isCropped": False,
        "isGradient": False,
        "gradient": {"angle": 0, "colors": []},
        "isAnimated": False,
        "SvgProperty": None,
        "layerIndex": idx,
        "originalSrc": filename
    }

def create_template4_manifest(objects: list, width: int = 1024, height: int = 512, source_image: str = "") -> dict:
    """Create a Template4 format manifest for the image viewer."""
    return {
        "Orientation": "Horizontal" if width >= height else "Vertical",
        "SvgShapes": "",
        "TriviaQuestions": None,
        "PageWidths": {"double": width},
        "PageHeights": {"double": height},
        "Id": f"scene-{datetime.now().strftime('%Y%m%d%H%M%S')}",
        "BankType": "Bank",
        "Name": "Generated Scene",
        "CsvFilePath": None,
        "Size": f"({width}x{height})",
        "IsInch": False,
        "IsDigitalMedia": True,
        "ConvertToBlackAndWhite": False,
        "AllowFontChanging": True,
        "AllowProductRename": True,
        "AllowSizeChange": True,
        "AllowCropping": False,
        "CropOnOff": False,
        "AllowFieldResize": True,
        "AllowFieldMove": True,
        "AllowFieldRotate": True,
        "AllowAddingTextField": True,
        "AllowAddingBackgroundField": True,
        "IsRssProduct": False,
        "AllowAddingImageField": True,
        "WidthCrop": width,
        "HeightCrop": height,
        "XCrop": 0,
        "YCrop": 0,
        "BaseImage": "",
        "IsGrayscale": False,
        "isVideoEditor": False,
        "isVideo": False,
        "isShowCrop": False,
        "scaleX": 1,
        "scaleY": 1,
        "pdfUrl": "",
        "thumbnailURL": "",
        "pages": [{
            "objectList": objects
        }],
        "metadata": {
            "generator": "visual-engine-ai-editor",
            "total_objects": len(objects),
            "created_at": datetime.now().isoformat(),
            "source_image": source_image
        }
    }

def download_and_rehost_layer(layer_url: str, layer_index: int, scene_id: str) -> str:
    """
    Download layer image from FAL AI and re-upload to DigitalOcean Spaces.
    Returns the new DO Spaces URL, hiding FAL AI URLs from client.
    """
    try:
        logger.info(f"Downloading layer {layer_index} from FAL AI...")
        
        # Download the layer image
        response = requests.get(layer_url, timeout=30)
        response.raise_for_status()
        
        # Generate unique filename
        layer_filename = f"{scene_id}_layer_{layer_index}.png"
        layer_path = f"layers/{layer_filename}"
        
        # Upload to DigitalOcean Spaces
        s3_client.upload_fileobj(
            io.BytesIO(response.content),
            DO_SPACES_BUCKET_NAME,
            layer_path,
            ExtraArgs={'ACL': 'public-read', 'ContentType': 'image/png'}
        )
        
        # Generate DO Spaces URL
        do_url = f"https://{DO_SPACES_BUCKET_NAME}.{DO_SPACES_ENDPOINT.replace('https://', '')}/{layer_path}"
        logger.info(f"Layer {layer_index} re-hosted: {do_url}")
        
        return do_url
        
    except Exception as e:
        logger.error(f"Error re-hosting layer {layer_index}: {e}")
        # Fallback to original URL if re-hosting fails
        return layer_url

def process_image_with_fal_layering(image_url: str, num_layers: int = 4, prompt: str = "") -> dict:
    """
    Process an image using Fal AI's Qwen Image Layering model to decompose it into layers.
    Returns manifest data for the viewer.
    """
    if not FAL_CLIENT_AVAILABLE:
        logger.warning("FAL client not available, returning single-layer scene")
        return {
            "objects": [create_template4_scene_object(image_url, 0)],
            "width": 1024,
            "height": 512
        }
    
    try:
        FAL_KEY = os.getenv("FAL_KEY")
        if not FAL_KEY:
            logger.warning("FAL_KEY not set, skipping layering")
            return {
                "objects": [create_template4_scene_object(image_url, 0)],
                "width": 1024,
                "height": 512
            }
        
        logger.info(f"Processing image with Fal AI layering: {image_url}")
        
        arguments = {
            "image_url": image_url,
            "num_inference_steps": 28,
            "guidance_scale": 5.0,
            "num_layers": num_layers,
            "enable_safety_checker": False,
            "output_format": "png",
            "prompt": prompt if prompt else "layered decomposition"
        }
        
        logger.info(f"Using layering prompt: {arguments['prompt']}")
        
        # Call Fal AI with timeout
        result = fal_client.subscribe(
            "fal-ai/qwen-image-layered",
            arguments=arguments,
            with_logs=True,
        )
        
        objects = []
        width = 1024
        height = 512
        
        if 'images' in result and result['images']:
            logger.info(f"Processing {len(result['images'])} layers from Fal AI")
            
            for i, img_info in enumerate(result['images']):
                layer_url = img_info['url']
                
                # Update dimensions from first image if available
                if i == 0 and 'width' in img_info and 'height' in img_info:
                    width = img_info['width']
                    height = img_info['height']
                    logger.info(f"Image dimensions: {width}x{height}")
                
                obj = create_template4_scene_object(layer_url, i, width, height, f"layer_{i}.png")
                objects.append(obj)
        
        logger.info(f"Successfully created {len(objects)} layer objects")
        return {
            "objects": objects,
            "width": width,
            "height": height
        }
        
    except Exception as e:
        logger.error(f"Error during FAL layering: {e}")
        # Fallback to single layer
        return {
            "objects": [create_template4_scene_object(image_url, 0)],
            "width": 1024,
            "height": 512
        }

def upload_scene_viewer_to_spaces(scene_data: dict, scene_id: str) -> dict:
    """
    Upload the scene viewer HTML and scene data to DigitalOcean Spaces.
    Returns URLs for accessing the viewer.
    """
    try:
        # Create scene.js file content
        js_content = f"window.SCENE_DATA = {json.dumps(scene_data, indent=2)};"
        
        # Upload scene.js
        scene_js_key = f"viewers/{scene_id}/scene.js"
        s3_client.put_object(
            Bucket=DO_SPACES_BUCKET_NAME,
            Key=scene_js_key,
            Body=js_content.encode('utf-8'),
            ContentType='application/javascript',
            ACL='public-read'
        )
        
        # Read and upload viewer_template.html
        script_dir = Path(__file__).parent
        template_path = script_dir / "viewer_template.html"
        
        if template_path.exists():
            with open(template_path, 'r') as f:
                html_content = f.read()
            
            viewer_html_key = f"viewers/{scene_id}/viewer.html"
            s3_client.put_object(
                Bucket=DO_SPACES_BUCKET_NAME,
                Key=viewer_html_key,
                Body=html_content.encode('utf-8'),
                ContentType='text/html',
                ACL='public-read'
            )
            
            # Build public URLs
            endpoint_clean = DO_SPACES_ENDPOINT.replace('https://', '').replace('http://', '').strip()
            base_url = f"https://{DO_SPACES_BUCKET_NAME}.{endpoint_clean}/viewers/{scene_id}"
            
            logger.info(f"Uploaded viewer to: {base_url}")
            
            return {
                "viewer_url": f"{base_url}/viewer.html",
                "scene_data_url": f"{base_url}/scene.js",
                "scene_id": scene_id
            }
        else:
            logger.error(f"viewer_template.html not found at {template_path}")
            return None
            
    except Exception as e:
        logger.error(f"Error uploading scene viewer: {e}")
        return None

def parse_widget_response(text: str) -> dict:
    """Parses Gemini response to extract message, XML, JSON, HTML, CSS, and JS blocks."""
    result = {
        "html": "",
        "css": "",
        "js": "",
        "manifest": "",
        "text": ""
    }
    
    # Message block (mapped to 'text' for API consistency)
    message_match = re.search(r"```message\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    if message_match:
        msg = message_match.group(1).strip()
        msg = re.sub(r"<[^>]+>", "", msg)
        msg = re.sub(r"```[\s\S]*?```", "", msg)
        msg = msg[:200].strip()
        result["text"] = msg or "✨ Widget created successfully!"
    else:
        result["text"] = "✨ Widget created successfully!"

    def extract_block(lang):
        # Precise regex to avoid matching 'json' when looking for 'js'
        # Matches ```lang followed by whitespace or end of line
        regex = rf"```(?:{lang})(?:\s+|$)([\s\S]*?)\s*```"
        match = re.search(regex, text, re.IGNORECASE)
        return match.group(1).strip() if match else None

    result["html"] = extract_block("html")
    result["css"] = extract_block("css")
    result["js"] = extract_block("javascript|js")

    # Manifest (JSON blocks)
    json_blocks = re.findall(r"```json\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    manifest_found = None
    for block in json_blocks:
        if "configSchema" in block or "WidgetArchitect" in block:
            manifest_found = block
            break
    if not manifest_found and json_blocks:
        manifest_found = json_blocks[0]
    
    if manifest_found:
        cleaned_json = re.sub(r"//.*$", "", manifest_found, flags=re.MULTILINE)
        result["manifest"] = cleaned_json

    # Link validation for HTML - Ensure styles.css and script.js are included
    if result["html"]:
        html = result["html"]
        if "styles.css" not in html.lower():
            if "</head>" in html.lower():
                html = re.sub(r"(\s*)</head>", r'\1    <link rel="stylesheet" href="styles.css">\n</head>', html, flags=re.IGNORECASE)
            elif "<head>" in html.lower():
                html = re.sub(r"<head>", r'<head>\n    <link rel="stylesheet" href="styles.css">', html, flags=re.IGNORECASE)
            else:
                html = f'<link rel="stylesheet" href="styles.css">\n{html}'
        
        if "script.js" not in html.lower():
            if "</body>" in html.lower():
                html = re.sub(r"(\s*)</body>", r'\1    <script src="script.js"></script>\n</body>', html, flags=re.IGNORECASE)
            elif "</html>" in html.lower():
                html = re.sub(r"(\s*)</html>", r'\1<script src="script.js"></script>\n</html>', html, flags=re.IGNORECASE)
            else:
                html = f'{html}\n<script src="script.js"></script>'
        result["html"] = html

    return result

@app.post("/api/users/register", response_model=TokenResponse)
async def register(user_data: UserRegister):
    """Register a new user"""
    new_user = create_user(user_data)
    if not new_user:
        raise HTTPException(status_code=400, detail="Email already registered")
    
    access_token = create_access_token(str(new_user["_id"]))
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": user_doc_to_response(new_user)
    }

@app.post("/api/users/login", response_model=TokenResponse)
async def login(credentials: UserLogin):
    """Login user"""
    user = verify_user_credentials(credentials.email, credentials.password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password")
    
    access_token = create_access_token(str(user["_id"]))
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": user_doc_to_response(user)
    }

@app.post("/api/users/request-password-reset")
async def request_password_reset(request: ForgotPasswordRequest):
    """Request password reset"""
    from auth import get_user_by_email
    user = get_user_by_email(request.email)
    if not user:
        # For security, don't reveal if email exists
        return {"message": "If email exists, reset link has been sent"}
    
    reset_token = create_password_reset_token(request.email)
    email_sent, token = send_password_reset_email(request.email, reset_token)
    
    # For development mode, return the token so user can test without email
    response = {"message": "Password reset token created"}
    if token:  # Token returned means dev mode or email failed
        response["dev_token"] = token
        response["message"] += " (Dev Mode - use token below)"
    
    return response

@app.post("/api/users/reset-password")
async def reset_password(request: ResetPasswordRequest):
    """Reset password using token"""
    success = reset_password_by_token(request.token, request.newPassword)
    if not success:
        raise HTTPException(status_code=400, detail="Invalid or expired token")
    
    return {"message": "Password reset successfully"}

@app.get("/api/users/me", response_model=UserResponse)
async def get_current_user_info(current_user = Depends(get_current_user)):
    """Get current user info"""
    return user_doc_to_response(current_user)

    return {
        "message": f"Plan upgraded to {request.plan}",
        "user": user_doc_to_response(updated_user)
    }

@app.get("/api/plans")
async def get_plans():
    """Get all available pricing plans"""
    plans = get_all_plans()
    # Convert ObjectId to string for JSON serialization
    for plan in plans:
        plan["_id"] = str(plan["_id"])
    return plans

@app.get("/api/users/credits", response_model=UnifiedCreditsResponse)
async def get_unified_credits(current_user = Depends(get_current_user)):
    """Get unified credit statistics for current user"""
    stats = get_user_usage_stats(str(current_user["_id"]))
    if not stats:
        raise HTTPException(status_code=404, detail="User not found")
    
    return {
        "used": stats.get("unitsUsed", 0),
        "total": stats.get("maxUnits", 0),
        "remaining": stats.get("remainingUnits", 0),
        "plan": stats.get("plan", "Free Tier")
    }

@app.get("/api/users/usage")
async def get_usage(current_user = Depends(get_current_user)):
    """Get usage stats for current user"""
    stats = get_user_usage_stats(str(current_user["_id"]))
    if not stats:
        raise HTTPException(status_code=404, detail="User not found")
    return stats

@app.get("/api/users/billing-history")
async def get_billing(current_user = Depends(get_current_user)):
    """Get billing history for current user"""
    history = get_billing_history(str(current_user["_id"]))
    for bill in history:
        bill["_id"] = str(bill["_id"])
    return history

@app.get("/api/users/points/used", response_model=PointsResponse)
async def get_points_used(current_user = Depends(get_current_user)):
    """Get total points used by the user"""
    return {"points": current_user.get("units", 0)}

@app.get("/api/users/points/total", response_model=PointsResponse)
async def get_points_total(current_user = Depends(get_current_user)):
    """Get total points assigned to the user"""
    return {"points": current_user.get("maxUnits", 0)}


@app.post("/api/users/sync", response_model=SyncResponse)
async def sync_user(authorization: str = Header(None)):
    """
    Sync user from external auth system and return API Key
    
    This endpoint receives a Bearer token from the external authentication system,
    decodes it to extract user information (email, name), and either:
    1. Returns existing user's API key if user exists
    2. Creates new user and returns new API key if user doesn't exist
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authorization header with Bearer token required")
    
    token = authorization.split(" ")[1]
    
    # Decode the external token to get user info
    try:
        from jose import jwt
        # Decode without verification (external system already verified it)
        # Skip expiration check since external system manages token lifecycle
        decoded = jwt.decode(
            token, 
            key="",  # No key needed when verify_signature is False
            options={
                "verify_signature": False,
                "verify_exp": False,  # Skip expiration check
                "verify_aud": False,
                "verify_iat": False
            }
        )
        
        # Extract user info from token
        # Check multiple possible field names for email
        email = (
            decoded.get("userEmail") or  # Your frontend uses this
            decoded.get("email") or 
            decoded.get("sub") or 
            decoded.get("user_email")
        )
        
        # Check multiple possible field names for name
        full_name = (
            decoded.get("userName") or  # Your frontend uses this
            decoded.get("name") or 
            decoded.get("fullName") or 
            decoded.get("full_name") or 
            ""
        )
        
        if not email:
            raise HTTPException(status_code=400, detail="Token does not contain email information")
        
    except HTTPException:
        raise  # Re-raise HTTP exceptions
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Invalid token: {str(e)}")
    
    # Sync user with the extracted information
    user = sync_user_with_api_key(email, full_name)
    
    return {
        "apiKey": user["apiKey"],
        "user": user_doc_to_response(user)
    }


@app.post("/api/generate/prompt", response_class=JSONResponse)
async def generate_from_prompt(
    request: ImageGenPromptRequest,
    current_user = Depends(get_current_user)
):
    """Generate image from prompt only (4 credits base + modifiers)"""
    global client
    
    # Validate and map aspect ratio
    validated_ratio = validate_aspect_ratio(request.aspect_ratio)
    
    # Calculate costs using helper function
    cost = calculate_image_gen_credits("prompt_only", request.is_hd, request.is_1080p)
    
    user_id = str(current_user["_id"])
    if current_user.get("units", 0) + cost > current_user.get("maxUnits", 0):
        raise HTTPException(status_code=429, detail="Insufficient credits")

    if not client:
        raise HTTPException(status_code=500, detail="Gemini client not initialized")

    try:
        model_name = "gemini-3-pro-image-preview"
        response = client.models.generate_content(
            model=model_name,
            contents=[request.prompt],
            config=types.GenerateContentConfig(
                response_modalities=["Image"],
                image_config=types.ImageConfig(aspect_ratio=validated_ratio)
            )
        )
        
        image_data = None
        if response.parts:
            for part in response.parts:
                if part.inline_data:
                    image_data = part.inline_data.data
                    break
        
        if not image_data:
            raise HTTPException(status_code=500, detail="No image content returned")

        # Upload to DO Spaces
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        unique_id = str(uuid.uuid4())[:8]
        filename = f"generated_images/{timestamp}_{unique_id}.png"
        
        s3_client.put_object(
            Bucket=DO_SPACES_BUCKET_NAME,
            Key=filename,
            Body=image_data,
            ContentType='image/png',
            ACL='public-read'
        )
        
        endpoint_for_url = DO_SPACES_ENDPOINT.replace('https://', '').replace('http://', '').strip()
        uploaded_url = f"https://{DO_SPACES_BUCKET_NAME}.{endpoint_for_url}/{filename}"
        
        increment_user_units(user_id, cost)
        log_usage(user_id, "prompt_gen", validated_ratio, True, uploaded_url)
        
        # Generate related text for chatbot
        text_response = ""
        try:
            text_model = "gemini-2.0-flash"
            prompt_text = f"You are a professional Creative Director. A user has just generated an image based on the prompt: '{request.prompt}'. Provide a grounded, insightful, and natural-sounding comment on the result. Focus on elements like composition, lighting, or how well the aesthetic matches the intent. Avoid being overly enthusiastic or using robotic praise (e.g., avoid 'Wow!', 'Incredible!', 'Stunning!'). Be concise (2 sentences)."
            text_gen_res = client.models.generate_content(
                model=text_model,
                contents=[prompt_text]
            )
            text_response = text_gen_res.text
        except Exception as e:
            print(f"Text generation failed: {e}")
            text_response = "Image generated successfully."

        return JSONResponse(content={
            "url": uploaded_url, 
            "name": f"{timestamp}_{unique_id}.png", 
            "text": text_response,
            "credits_used": cost
        })
        
    except Exception as e:
        log_usage(user_id, "prompt_gen", validated_ratio, False)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/generate/edit", response_class=JSONResponse)
async def generate_edit(
    file: UploadFile = File(...),
    prompt: str = Form(...),
    aspect_ratio: str = Form("1:1"),
    is_hd: bool = Form(False),
    is_1080p: bool = Form(False),
    current_user = Depends(get_current_user)
):
    """Image + Prompt editing (6 credits base + modifiers)"""
    global client
    
    # Debug logging
    logger.info(f"Edit request - aspect_ratio received: '{aspect_ratio}'")
    
    # Validate and map aspect ratio
    validated_ratio = validate_aspect_ratio(aspect_ratio)
    logger.info(f"Edit request - validated_ratio: '{validated_ratio}'")
    
    # Calculate costs using helper function
    cost = calculate_image_gen_credits("image_edit", is_hd, is_1080p)
    
    user_id = str(current_user["_id"])
    available_credits = current_user.get("maxUnits", 0) - current_user.get("units", 0)
    if available_credits < cost:
        raise HTTPException(status_code=429, detail=f"Insufficient credits. Required: {cost}, Available: {available_credits}")

    try:
        image_bytes = await file.read()
        pil_image = Image.open(io.BytesIO(image_bytes))
        
        # Resize image if it's too large to prevent PIL warnings and processing issues
        pil_image = resize_large_image(pil_image)
        
        model_name = "gemini-3-pro-image-preview"
        
        # Add retry logic for Gemini API failures
        max_retries = 3
        retry_count = 0
        
        while retry_count < max_retries:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=[prompt, pil_image],
                    config=types.GenerateContentConfig(
                        response_modalities=["Image"],
                        image_config=types.ImageConfig(aspect_ratio=validated_ratio)
                    )
                )
                break  # Success, exit retry loop
            except Exception as api_error:
                retry_count += 1
                if "503" in str(api_error) or "Service Unavailable" in str(api_error):
                    if retry_count < max_retries:
                        logger.warning(f"Gemini API returned 503, retrying... ({retry_count}/{max_retries})")
                        time.sleep(2 ** retry_count)  # Exponential backoff
                        continue
                    else:
                        raise HTTPException(status_code=503, detail="Gemini API is temporarily unavailable. Please try again later.")
                else:
                    # Re-raise non-503 errors immediately
                    raise api_error
        
        image_data = None
        if response.parts:
            for part in response.parts:
                if part.inline_data:
                    image_data = part.inline_data.data
                    break
        
        if not image_data:
            raise HTTPException(status_code=500, detail="No image content returned")

        filename = f"edited_images/{datetime.now().strftime('%Y%m%d_%H%M%S')}_{str(uuid.uuid4())[:8]}.png"
        s3_client.put_object(
            Bucket=DO_SPACES_BUCKET_NAME,
            Key=filename,
            Body=image_data,
            ContentType='image/png',
            ACL='public-read'
        )
        
        endpoint_for_url = DO_SPACES_ENDPOINT.replace('https://', '').replace('http://', '').strip()
        uploaded_url = f"https://{DO_SPACES_BUCKET_NAME}.{endpoint_for_url}/{filename}"
        
        increment_user_units(user_id, cost)
        log_usage(user_id, "edit_gen", validated_ratio, True, uploaded_url)
        
        # Generate related text for chatbot
        text_response = ""
        try:
            text_model = "gemini-2.0-flash"
            prompt_text = f"You are a professional Creative Director. A user has just edited an image using this modification request: '{prompt}'. Provide a grounded, insightful, and natural comment on the changes. Focus on how the modification affects the overall mood or technical execution. Avoid hyperbolic enthusiasm. Be concise (2 sentences)."
            text_gen_res = client.models.generate_content(
                model=text_model,
                contents=[prompt_text]
            )
            text_response = text_gen_res.text
        except Exception as e:
            print(f"Text generation failed: {e}")
            text_response = "Image edited successfully."

        return JSONResponse(content={
            "url": uploaded_url, 
            "text": text_response,
            "credits_used": cost
        })
        
    except HTTPException:
        # Re-raise HTTPExceptions (like 503 for Gemini API unavailable)
        log_usage(user_id, "edit_gen", validated_ratio, False)
        raise
    except Exception as e:
        log_usage(user_id, "edit_gen", validated_ratio, False)
        error_msg = str(e)
        
        # Provide more specific error messages
        if "503" in error_msg or "Service Unavailable" in error_msg:
            raise HTTPException(status_code=503, detail="AI service temporarily unavailable. Please try again in a few minutes.")
        elif "decompression bomb" in error_msg.lower():
            raise HTTPException(status_code=400, detail="Image too large. Please use a smaller image (max ~90 million pixels).")
        elif "invalid image" in error_msg.lower() or "cannot identify image file" in error_msg.lower():
            raise HTTPException(status_code=400, detail="Invalid image format. Please use JPG, PNG, or WebP.")
        else:
            logger.error(f"Image edit error: {error_msg}")
            raise HTTPException(status_code=500, detail=f"Image editing failed: {error_msg}")

@app.post("/api/generate/text")
async def generate_text(request: TextGenRequest, current_user = Depends(get_current_user)):
    """Gemini text response for chatbot (1 credit)"""
    global client
    cost = 1
    user_id = str(current_user["_id"])
    
    if current_user.get("units", 0) + cost > current_user.get("maxUnits", 0):
        raise HTTPException(status_code=429, detail="Insufficient credits")

    try:
        # Use a text model like gemini-2.0-flash
        model_name = "gemini-2.0-flash"
        response = client.models.generate_content(
            model=model_name,
            contents=[request.prompt]
        )
        
        text_response = response.text
        increment_user_units(user_id, cost)
        log_usage(user_id, "text_gen", "N/A", True)
        
        return {"text": text_response, "credits_used": cost}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/generate/image-editor")
async def open_image_editor(
    image_url: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    num_layers: int = Form(4),
    edit_prompt: str = Form(""),
    current_user = Depends(get_current_user)
):
    """
    Open an interactive image editor for a generated image.
    
    Uses Fal AI's Qwen Image Layering model to decompose the image into editable layers,
    then displays them in an interactive canvas-based viewer where users can:
    - Move, resize, rotate layers
    - Adjust visibility, scale, and properties
    - Apply effects (brightness, contrast, saturation, etc.)
    - Export the edited scene
    
    Accepts either image_url OR file upload.
    Cost: FREE (credits disabled)
    """
    credits_to_deduct = 0
    user_id = str(current_user["_id"])
    
    # Validate input - need either image_url or file
    if not image_url and not file:
        raise HTTPException(status_code=400, detail="Either image_url or file must be provided")
    
    # Credits disabled for image-editor
    # available_credits = current_user.get("maxUnits", 0) - current_user.get("units", 0)
    # if available_credits < credits_to_deduct:
    #     raise HTTPException(
    #         status_code=429, 
    #         detail=f"Insufficient credits. Required: {credits_to_deduct}, Available: {available_credits}"
    #     )
    
    try:
        # Handle file upload if provided
        if file:
            logger.info(f"Processing uploaded file: {file.filename}")
            
            # Upload file to DO Spaces first
            file_content = await file.read()
            filename = f"layer_editor_uploads/{datetime.now().strftime('%Y%m%d_%H%M%S')}_{str(uuid.uuid4())[:8]}_{file.filename}"
            
            s3_client.put_object(
                Bucket=DO_SPACES_BUCKET_NAME,
                Key=filename,
                Body=file_content,
                ContentType=file.content_type or 'image/png',
                ACL='public-read'
            )
            
            endpoint_for_url = DO_SPACES_ENDPOINT.replace('https://', '').replace('http://', '').strip()
            image_url = f"https://{DO_SPACES_BUCKET_NAME}.{endpoint_for_url}/{filename}"
            
        logger.info(f"Opening image editor for: {image_url}")
        
        # Generate unique scene ID first
        scene_id = f"scene_{uuid.uuid4().hex[:12]}"
        
        # Process image with FAL layering service
        layer_data = process_image_with_fal_layering(image_url, num_layers, edit_prompt)
        
        # Re-host all layers to DigitalOcean Spaces (hide FAL URLs from client)
        logger.info(f"Re-hosting {len(layer_data['objects'])} layers to DigitalOcean Spaces...")
        for i, layer_obj in enumerate(layer_data["objects"]):
            original_url = layer_obj["DefaultImageUrl"]
            if "fal.media" in original_url or "v3b.fal" in original_url:
                # Download from FAL and upload to DO Spaces
                new_url = download_and_rehost_layer(original_url, i, scene_id)
                layer_obj["DefaultImageUrl"] = new_url
                logger.info(f"Layer {i} URL updated: {original_url[:50]}... -> {new_url[:50]}...")
        
        # Create Template4 manifest with re-hosted URLs
        manifest = create_template4_manifest(
            layer_data["objects"],
            layer_data["width"],
            layer_data["height"],
            image_url
        )
        
        # Upload viewer to DO Spaces
        viewer_urls = upload_scene_viewer_to_spaces(manifest, scene_id)
        
        if not viewer_urls:
            raise HTTPException(status_code=500, detail="Failed to upload image editor")
        
        # Credits disabled - no deduction
        # increment_user_units(user_id, credits_to_deduct)
        
        # Log usage
        log_usage(
            user_id=user_id,
            operation="image_editor",
            aspect_ratio="N/A",
            success=True
        )
        
        return JSONResponse(content={
            "viewer_url": viewer_urls["viewer_url"],
            "scene_data_url": viewer_urls["scene_data_url"],
            "scene_id": scene_id,
            "num_layers": len(layer_data["objects"]),
            "image_dimensions": {
                "width": layer_data["width"],
                "height": layer_data["height"]
            },
            "credits_used": credits_to_deduct,
            "message": f"Image editor loaded with {len(layer_data['objects'])} editable layers"
        })
        
    except Exception as e:
        logger.error(f"Image editor error: {str(e)}")
        log_usage(user_id, "image_editor", "N/A", False)
        raise HTTPException(status_code=500, detail=f"Failed to open image editor: {str(e)}")

@app.post("/api/generate/export-edited-scene")
async def export_edited_scene(
    scene_data: str = Form(...),
    current_user = Depends(get_current_user)
):
    """
    Export an edited scene from the image editor.
    Returns a downloadable JSON file with all layer modifications.
    
    Cost: 0 credits (free export)
    """
    user_id = str(current_user["_id"])
    
    try:
        # Parse the scene data
        scene = json.loads(scene_data)
        
        # Create export file
        export_data = {
            "timestamp": datetime.now().isoformat(),
            "user_id": user_id,
            "scene": scene
        }
        
        # Generate filename
        filename = f"exported_scene_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        
        # Return JSON for download
        return JSONResponse(
            content=export_data,
            media_type="application/json",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )
        
    except Exception as e:
        logger.error(f"Export error: {str(e)}")
        raise HTTPException(status_code=400, detail=f"Failed to export scene: {str(e)}")

@app.get("/")
async def read_root():
    return FileResponse('index.html')

@app.get("/demo")
async def read_demo():
    return FileResponse('demo_frontend.html')

@app.get("/demo_frontend.html")
async def read_demo_frontend():
    return FileResponse('demo_frontend.html')

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)

# --- Widget Builder Features ---

@app.post("/api/widget/generate", response_model=WidgetResponse)
async def generate_widget(
    prompt: str = Form(...),
    file: Optional[UploadFile] = File(None),
    current_user = Depends(get_current_user)
):
    """Generate a widget from prompt (4 credits base, 6 if image provided via multi-part)"""
    credits_to_deduct = 10 if file else 8
    
    # Check credits
    if current_user["units"] + credits_to_deduct > current_user["maxUnits"]:
        raise HTTPException(status_code=402, detail=f"Insufficient credits. Required: {credits_to_deduct}, Available: {current_user['maxUnits'] - current_user['units']}")

    try:
        # Build prompt parts
        prompt_parts = [f"{widget_prompts.get_system_prompt()}\n\nUSER PROMPT: {prompt}"]
        
        if file:
            img_bytes = await file.read()
            prompt_parts.append(types.Part.from_bytes(
                data=img_bytes,
                mime_type=file.content_type or "image/png"
            ))
            prompt_parts[0] += "\n\n**IMAGE PROVIDED**: Analyze the uploaded image and use it as a design reference."

        # Call Gemini
        response = client.models.generate_content(
            model='gemini-3-pro-preview',
            contents=prompt_parts
        )
        
        if not response.text:
            raise HTTPException(status_code=500, detail="Gemini failed to generate content")

        parsed = parse_widget_response(response.text)
        
        # Generate ZIP and upload to DigitalOcean
        widget_id = f"widget_{uuid.uuid4().hex[:8]}"
        zip_url = upload_widget_to_spaces(
            parsed.get("html"), 
            parsed.get("css"), 
            parsed.get("js"), 
            parsed.get("manifest"), 
            widget_id
        )
        parsed["zip_url"] = zip_url

        # Deduct credits
        increment_user_units(str(current_user["_id"]), credits_to_deduct)
        
        # Log usage
        log_usage(
            user_id=str(current_user["_id"]),
            operation="widget_gen",
            aspect_ratio="1:1",
            success=True
        )

        return {**parsed, "credits_used": credits_to_deduct}

    except Exception as e:
        print(f"Widget Gen Error: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/widget/edit", response_model=WidgetResponse)
async def edit_widget(
    editPrompt: str = Form(...),
    currentCode: str = Form(...), # Passed as JSON string
    file: Optional[UploadFile] = File(None),
    current_user = Depends(get_current_user)
):
    """Edit an existing widget (6 credits)"""
    credits_to_deduct = 10
    
    # Check credits
    if current_user["units"] + credits_to_deduct > current_user["maxUnits"]:
        raise HTTPException(status_code=402, detail=f"Insufficient credits. Required: {credits_to_deduct}, Available: {current_user['maxUnits'] - current_user['units']}")

    try:
        # Parse the JSON string for currentCode
        import json
        try:
            code_dict = json.loads(currentCode)
        except Exception:
            raise HTTPException(status_code=400, detail="currentCode must be a valid JSON string")

        current_code_context = f"""
CURRENT WIDGET CODE:

--- HTML ---
{code_dict.get('html', '')}

--- CSS ---
{code_dict.get('css', '')}

--- JAVASCRIPT ---
{code_dict.get('js', '')}

--- MANIFEST ---
{code_dict.get('manifest', '{}')}
"""
        prompt_parts = [ f"{widget_prompts.get_edit_system_prompt()}\n\n{current_code_context}\n\nMODIFICATION REQUEST: {editPrompt}" ]
        
        if file:
            img_bytes = await file.read()
            prompt_parts.append(types.Part.from_bytes(
                data=img_bytes,
                mime_type=file.content_type or "image/png"
            ))
            prompt_parts[0] += "\n\n**IMAGE PROVIDED**: Use this image as a reference for modifications."

        # Call Gemini
        response = client.models.generate_content(
            model='gemini-3-pro-preview',
            contents=prompt_parts
        )
        
        if not response.text:
            raise HTTPException(status_code=500, detail="Gemini failed to generate content")

        parsed = parse_widget_response(response.text)
        
        # Generate ZIP and upload to DigitalOcean
        widget_id = f"widget_{uuid.uuid4().hex[:8]}"
        zip_url = upload_widget_to_spaces(
            parsed.get("html"), 
            parsed.get("css"), 
            parsed.get("js"), 
            parsed.get("manifest"), 
            widget_id
        )
        parsed["zip_url"] = zip_url

        # Deduct credits
        increment_user_units(str(current_user["_id"]), credits_to_deduct)
        
        # Log usage
        log_usage(
            user_id=str(current_user["_id"]),
            operation="widget_edit",
            aspect_ratio="1:1",
            success=True
        )

        return {**parsed, "credits_used": credits_to_deduct}

    except Exception as e:
        print(f"Widget Edit Error: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))
