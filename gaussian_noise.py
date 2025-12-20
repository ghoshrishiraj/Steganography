"""
GAUSSIAN NOISE INTRODUCTION
"""
import cv2
import numpy as np

# Load encrypted image
img = cv2.imread('encryp.png')

# Define noise factor
noise_factor = 0.001

# Calculate standard deviation based on noise factor
stddev = noise_factor * 255

# Add Gaussian noise with mean 0 and the calculated standard deviation
noise = np.random.normal(loc=0, scale=stddev, size=img.shape)
encrypted_img = np.clip(img + noise, 0, 255).astype(np.uint8)

# Save the image with noise
cv2.imwrite('gnoise.png', encrypted_img)
cv2.imshow('Gaussian Noised Image', encrypted_img)
cv2.imshow('Before Gaussian Noise', img)
cv2.waitKey(0)
cv2.destroyAllWindows()
