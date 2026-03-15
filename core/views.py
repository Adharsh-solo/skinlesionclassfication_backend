import os
import base64
import torch
import timm
from PIL import Image
from torchvision import transforms
from django.conf import settings
from rest_framework import generics, status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from django.contrib.auth.models import User
from .models import Prediction
from .serializers import RegisterSerializer, PredictionSerializer

CLASSES = {
    0: 'Melanoma',
    1: 'Melanocytic Nevus',
    2: 'Basal Cell Carcinoma',
    3: 'Actinic Keratosis',
    4: 'Benign Keratosis',
    5: 'Dermatofibroma',
    6: 'Vascular Lesion'
}

device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
try:
    model_path = os.path.join(settings.BASE_DIR, 'ml_models', 'skin_lesion_model.pth')
    model = timm.create_model('efficientnet_b4', pretrained=False, num_classes=7)
    # The user model may not have been trained with weights_only=True compatibility in all torch versions, dropping it for safety
    model.load_state_dict(torch.load(model_path, map_location=device))
    model.to(device)
    model.eval()
    print("Model loaded successfully.")
except Exception as e:
    model = None
    print(f"Warning: Could not load model from {model_path}. Error: {e}")

transform = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
])

class RegisterView(generics.CreateAPIView):
    queryset = User.objects.all()
    permission_classes = (AllowAny,)
    serializer_class = RegisterSerializer

class PredictView(APIView):
    permission_classes = (IsAuthenticated,)

    def post(self, request, *args, **kwargs):
        if 'image' not in request.FILES:
            return Response({'error': 'No image provided'}, status=status.HTTP_400_BAD_REQUEST)
        
        if model is None:
            return Response({'error': 'Prediction model is not loaded'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        
        image_file = request.FILES['image']
        
        try:
            pil_image = Image.open(image_file).convert('RGB')
            input_tensor = transform(pil_image).unsqueeze(0).to(device)
            
            with torch.no_grad():
                outputs = model(input_tensor)
                probabilities = torch.nn.functional.softmax(outputs[0], dim=0)
                confidence, predicted_idx = torch.max(probabilities, 0)
                
            predicted_class = CLASSES[predicted_idx.item()]
            confidence_pct = round(confidence.item() * 100, 2)
            
            image_file.seek(0)
            img_bytes = image_file.read()
            content_type = getattr(image_file, 'content_type', 'image/jpeg')
            encoded_string = base64.b64encode(img_bytes).decode('utf-8')
            base64_image = f"data:{content_type};base64,{encoded_string}"

            prediction = Prediction.objects.create(
                user=request.user,
                image=base64_image,
                predicted_class=predicted_class,
                confidence=confidence_pct
            )
            
            serializer = PredictionSerializer(prediction)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
            
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class HistoryView(generics.ListAPIView):
    permission_classes = (IsAuthenticated,)
    serializer_class = PredictionSerializer
    
    def get_queryset(self):
        return Prediction.objects.filter(user=self.request.user).order_by('-created_at')

class HistoryDeleteView(generics.DestroyAPIView):
    permission_classes = (IsAuthenticated,)
    serializer_class = PredictionSerializer
    
    def get_queryset(self):
        return Prediction.objects.filter(user=self.request.user)
