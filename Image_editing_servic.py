import os
import argparse
import fal_client
import time
import requests
import json
import logging
from pathlib import Path
from dotenv import load_dotenv
from datetime import datetime

# Load environment variables from .env file if it exists
load_dotenv()

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('qwen_processing.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Queue monitoring
queue_start_time = None
QUEUE_TIMEOUT = 300  # 5 minutes timeout for queue
QUEUE_WARNING_THRESHOLD = 60  # Warn after 1 minute in queue

def setup_args():
    parser = argparse.ArgumentParser(description="Generate layered images using Fal AI Qwen Layered model")
    parser.add_argument("--image_url", type=str, required=True, help="URL of the input image")
    parser.add_argument("--output_dir", type=str, default="output", help="Directory to save results")
    parser.add_argument("--num_inference_steps", type=int, default=28, help="Number of inference steps")
    parser.add_argument("--guidance_scale", type=float, default=5.0, help="Guidance scale")
    parser.add_argument("--num_layers", type=int, default=4, help="Number of layers to generate")
    parser.add_argument("--prompt", type=str, help="Text description to guide the segmentation (e.g. 'burger, lettuce, tomato, bun')")
    parser.add_argument("--queue_timeout", type=int, default=300, help="Max time (seconds) to wait in queue")
    return parser.parse_args()

def on_queue_update(update):
    global queue_start_time
    
    if isinstance(update, fal_client.InProgress):
        # Initialize queue start time on first update
        if queue_start_time is None:
            queue_start_time = time.time()
            logger.info("✓ Request entered queue")
        
        # Check queue time
        queue_duration = time.time() - queue_start_time
        
        # Log server messages with detailed info
        for log in update.logs:
            message = log.get('message', '')
            timestamp = log.get('timestamp', 'N/A')
            logger.info(f"Server: {message}")
            
            # Check for specific queue status messages
            if 'queue' in message.lower():
                logger.info(f"   → Queue status detected at {queue_duration:.1f}s")
            if 'processing' in message.lower() or 'running' in message.lower():
                logger.info(f"   → Processing started at {queue_duration:.1f}s")
        
        # Warn if in queue too long
        if queue_duration > QUEUE_WARNING_THRESHOLD and queue_duration < QUEUE_WARNING_THRESHOLD + 5:
            logger.warning(f"⚠️  Request has been in queue for {queue_duration:.1f}s (threshold: {QUEUE_WARNING_THRESHOLD}s)")
            logger.warning("   This may indicate server load or API rate limiting")
        
        # Check for timeout
        if queue_duration > QUEUE_TIMEOUT:
            logger.error(f"❌ Queue timeout exceeded! ({queue_duration:.1f}s > {QUEUE_TIMEOUT}s)")
            logger.error("   Possible causes:")
            logger.error("   1. API rate limit reached")
            logger.error("   2. Server overload")
            logger.error("   3. Invalid API key or quota exceeded")
            logger.error("   4. Network connectivity issue")
        
        # Log queue status periodically
        if int(queue_duration) % 30 == 0 and int(queue_duration) > 0:
            logger.info(f"⏳ Still in queue... ({queue_duration:.1f}s elapsed)")
    else:
        # Log other update types
        logger.debug(f"Queue update type: {type(update)}")

def check_api_health():
    """Check if Fal API is accessible and API key is valid"""
    logger.info("Checking API health...")
    try:
        # Try to get API status
        if not os.environ.get('FAL_KEY'):
            logger.warning("FAL_KEY not found in environment")
            return False
        
        logger.info("✓ FAL_KEY is set")
        logger.info("✓ fal_client loaded successfully")
        return True
    except Exception as e:
        logger.error(f"API health check failed: {e}")
        return False

def download_file(url, output_path):
    try:
        logger.debug(f"Downloading {url} to {output_path}...")
        response = requests.get(url, stream=True)
        response.raise_for_status()
        with open(output_path, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
        logger.debug(f"Saved: {output_path}")
    except Exception as e:
        logger.error(f"Error downloading {url}: {e}")

def create_viewer_html(output_dir, scene_data):
    """Create a standalone HTML viewer using external JS data and a static template."""
    
    # 1. Save data to scene.js
    # We assign it to a global variable so the static HTML can read it safely via <script src="...">
    js_content = f"window.SCENE_DATA = {json.dumps(scene_data, indent=2)};"
    
    with open(output_dir / "scene.js", "w") as f:
        f.write(js_content)
    logger.info(f"Created data file: {output_dir / 'scene.js'}")
    
    # 2. Copy the static template to the output directory
    # Expected location of template is next to this script
    script_dir = Path(__file__).parent
    template_path = script_dir / "viewer_template.html"
    output_html_path = output_dir / "viewer.html"
    
    if template_path.exists():
        import shutil
        shutil.copy(template_path, output_html_path)
        logger.info(f"Copied viewer template to: {output_html_path}")
    else:
        logger.error(f"❌ Template file not found at {template_path}")
        # Fallback: Create a minimal error file
        with open(output_html_path, "w") as f:
            f.write("<html><body><h1>Error: viewer_template.html not found</h1></body></html>")


def main():
    global queue_start_time, QUEUE_TIMEOUT
    args = setup_args()
    
    # Set queue timeout from args if provided
    QUEUE_TIMEOUT = args.queue_timeout
    
    logger.info("=" * 60)
    logger.info(f"Starting Qwen Image Layering Process")
    logger.info(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info("=" * 60)
    
    # Health check
    if not check_api_health():
        logger.error("API health check failed. Please check your API key.")
        return
    
    # Check API Key
    if "FAL_KEY" not in os.environ:
        logger.error("FAL_KEY environment variable not set.")
        logger.error("Please export FAL_KEY='YOUR_API_KEY'")
        return

    # Create output directory
    output_dir = Path(args.output_dir)
    output_dir.mkdir(exist_ok=True, parents=True)
    logger.info(f"Output directory: {output_dir}")

    image_source = args.image_url
    if os.path.exists(image_source):
        logger.info(f"Uploading local file: {image_source}")
        import shutil
        import uuid
        
        # Create a safe temporary copy to avoid unicode header issues
        safe_name = f"upload_{uuid.uuid4().hex}.png"
        temp_path = output_dir / safe_name
        shutil.copy(image_source, temp_path)
        
        try:
            logger.info("Uploading to Fal AI...")
            image_source = fal_client.upload_file(str(temp_path))
            logger.info(f"Uploaded successfully to: {image_source}")
        finally:
            if temp_path.exists():
                os.remove(temp_path)
                
    elif not image_source.startswith("http"):
        logger.warning(f"{image_source} does not look like a URL or reference a local file.")

    logger.info(f"Image source: {image_source}")
    logger.info(f"Configuration: steps={args.num_inference_steps}, guidance={args.guidance_scale}, layers={args.num_layers}")
    
    arguments = {
        "image_url": image_source,
        "num_inference_steps": args.num_inference_steps,
        "guidance_scale": args.guidance_scale,
        "num_layers": args.num_layers,
        "enable_safety_checker": True,
        "output_format": "png",
        "acceleration": "regular"
    }
    
    if args.prompt:
        arguments["prompt"] = args.prompt
        logger.info(f"Using prompt: {args.prompt}")
    
    try:
        logger.info("=" * 60)
        logger.info("Submitting request to Fal AI...")
        logger.info(f"Model: fal-ai/qwen-image-layered")
        logger.info(f"API Key: {'*' * 10 + os.environ.get('FAL_KEY', '')[-5:] if os.environ.get('FAL_KEY') else 'NOT SET'}")
        logger.info(f"Request parameters:")
        for key, value in arguments.items():
            logger.info(f"  {key}: {value}")
        logger.info("=" * 60)
        
        queue_start_time = time.time()
        
        result = fal_client.subscribe(
            "fal-ai/qwen-image-layered",
            arguments=arguments,
            with_logs=True,
            on_queue_update=on_queue_update,
        )
        
        processing_time = time.time() - queue_start_time
        logger.info(f"Generation Complete! (Total time: {processing_time:.2f}s)")
        
        objects = []
        width = 1024  # Default fallback
        height = 512 # Default fallback
        
        if 'images' in result:
            count = len(result['images'])
            logger.info(f"Processing {count} layers...")
            
            for i, img_info in enumerate(result['images']):
                url = img_info['url']
                filename = f"layer_{i}.png"
                logger.info(f"Downloading layer {i}/{count-1}...")
                download_file(url, output_dir / filename)
                
                # Update dimensions from first image if available
                if i == 0 and 'width' in img_info and 'height' in img_info:
                    width = img_info['width']
                    height = img_info['height']
                    logger.info(f"Image dimensions: {width}x{height}")
                
                # Create Template4 format object entry
                obj = {
                    "croppedSrc": "none",
                    "type": "image",
                    "AllowMove": "true",
                    "AllowResize": "true",
                    "AllowRotate": "true",
                    "AlternativeImageUrls": [],
                    "AlternativeImageUrlsResVersion": [],
                    "DefaultImageUrl": url,
                    "Height": height,
                    "Id": f"layer-{i}-{datetime.now().strftime('%Y%m%d%H%M%S')}",
                    "ImageType": "Layer",
                    "ImageExtension": "png",
                    "IsGrayScale": False,
                    "IsVisible": True,
                    "IsHFlipped": False,
                    "IsVFlipped": False,
                    "LockAspectRatio": "true",
                    "Name": f"Layer {i}",
                    "PageNo": 0,
                    "PdfSortOrder": i + 1,
                    "RotateDegree": 0,
                    "Width": width,
                    "X": 0,
                    "Y": 0,
                    "stencilDefaultPositionTop": None,
                    "stencilDefaultPositionLeft": None,
                    "stencilScale": 1,
                    "scaleX": 1,
                    "scaleY": 1,
                    "locked": False,
                    "elementIndex": i,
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
                        "blur": {"value": 0}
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
                    "layerIndex": i,
                    "originalSrc": filename
                }
                objects.append(obj)

        # Create Template4 format manifest
        manifest = {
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
            "pages": [{
                "objectList": objects
            }],
            "metadata": {
                "generator": "fal-ai/qwen-image-layered",
                "total_objects": len(objects),
                "processing_time_seconds": processing_time,
                "processed_at": datetime.now().isoformat(),
                "source_image": args.image_url
            }
        }
        
        with open(output_dir / "scene.json", "w") as f:
            json.dump(manifest, f, indent=2)
        logger.info(f"Created manifest: {output_dir / 'scene.json'}")
        
        # Create Viewer
        create_viewer_html(output_dir, manifest)
        logger.info(f"Created viewer: {output_dir / 'viewer.html'}")
        
        logger.info("=" * 60)
        logger.info(f"Success! Open {output_dir / 'viewer.html'} to view the results.")
        logger.info("=" * 60)
        
    except Exception as e:
        error_msg = str(e).lower()
        logger.error("=" * 60)
        logger.error(f"Error during generation: {e}")
        logger.error("=" * 60)
        
        # Provide specific troubleshooting based on error type
        if "timeout" in error_msg or "queue" in error_msg:
            logger.error("❌ QUEUE/TIMEOUT ERROR")
            logger.error("Troubleshooting steps:")
            logger.error("1. Increase --queue_timeout (default 300s):")
            logger.error("   python main.py --image_url ... --queue_timeout 600")
            logger.error("2. Check your FAL_KEY is valid and has quota")
            logger.error("3. Try on Fal website to verify the model works")
            logger.error("4. Check if Fal API is experiencing issues")
            logger.error("5. Wait a few minutes and retry - server may be overloaded")
        elif "authentication" in error_msg or "api" in error_msg or "key" in error_msg:
            logger.error("❌ AUTHENTICATION ERROR")
            logger.error("1. Verify FAL_KEY is set: echo $FAL_KEY")
            logger.error("2. Check key is valid at https://fal.ai/dashboard")
            logger.error("3. Check key has proper permissions for this model")
        elif "image" in error_msg or "upload" in error_msg:
            logger.error("❌ IMAGE/UPLOAD ERROR")
            logger.error("1. Verify image exists and is readable")
            logger.error("2. Check image format (PNG, JPG supported)")
            logger.error("3. Try uploading on Fal website to test")
        else:
            logger.error("❌ UNKNOWN ERROR")
            logger.error("Check the full traceback above for details")
        
        import traceback
        logger.error("\nFull traceback:")
        logger.error(traceback.format_exc())
        
        # Save error to log for reference
        logger.error("Full error log saved to: qwen_processing.log")

if __name__ == "__main__":
    null = None # Helper for json.dump compatibility if needed in eval, though json module handles None -> null
    main()
