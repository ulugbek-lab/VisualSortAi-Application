import io
from pathlib import Path
from starlette.concurrency import run_in_threadpool

import torch
import torch.nn as nn
import torchvision.transforms as transforms

from fastapi import FastAPI, UploadFile, File, HTTPException
from PIL import Image, UnidentifiedImageError
from torchvision.models import mobilenet_v2


app = FastAPI(title="VisualSort AI")


CLASSES = [
    "paper-cardboard",
    "glass",
    "metal",
    "plastic",
    "organic",
    "textile"
]

NUM_CLASSES = len(CLASSES)
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
MODEL_PATH = Path(__file__).resolve().parent / "visualsort_ai.pth"


device = torch.device(
    "cuda" if torch.cuda.is_available() else "cpu"
)


# Same preprocessing used during training
transform = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(
        mean=[0.485, 0.456, 0.406],
        std=[0.229, 0.224, 0.225]
    )
])


# Recreate MobileNetV2 architecture
model = mobilenet_v2(weights=None)

# Replace original 1000-class classifier with our 6 classes
model.classifier[1] = nn.Linear(
    model.classifier[1].in_features,
    NUM_CLASSES
)

# Load our trained weights
model.load_state_dict(
    torch.load(
        MODEL_PATH,
        map_location=device,
        weights_only=True
    )
)

model = model.to(device)
model.eval()


@app.get("/")
def root():
    return {
        "message": "VisualSort AI API is running"
    }


@app.post("/predict")
async def predict(file: UploadFile = File(...)):

    try:
        image_bytes = await file.read(MAX_UPLOAD_BYTES + 1)
    finally:
        await file.close()

    if len(image_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Image exceeds the 10 MiB limit")
    if not image_bytes:
        raise HTTPException(status_code=422, detail="Image is empty")

    return await run_in_threadpool(classify_image, image_bytes, file.filename)


def classify_image(image_bytes: bytes, filename: str | None):
    try:
        with Image.open(io.BytesIO(image_bytes)) as source:
            if source.width * source.height > MAX_IMAGE_PIXELS:
                raise HTTPException(status_code=413, detail="Image dimensions exceed the pixel limit")
            image = source.convert("RGB")
    except Image.DecompressionBombError:
        raise HTTPException(status_code=413, detail="Image dimensions exceed the pixel limit")
    except (UnidentifiedImageError, OSError, ValueError):
        raise HTTPException(status_code=422, detail="Invalid or unsupported image")

    image_tensor = (
        transform(image)
        .unsqueeze(0)
        .to(device)
    )

    with torch.no_grad():
        output = model(image_tensor)

        probabilities = torch.softmax(
            output,
            dim=1
        )[0]

        topk = torch.topk(
            probabilities,
            k=3
        )

    predictions = []

    for i in range(topk.indices.size(0)):

        class_index = topk.indices[i].item()
        label = CLASSES[class_index]

        confidence = (
            topk.values[i].item() * 100
        )

        predictions.append({
            "class": label,
            "confidence": round(confidence, 2)
        })

    return {
        "filename": filename,
        "prediction": predictions[0],
        "top_predictions": predictions
    }
