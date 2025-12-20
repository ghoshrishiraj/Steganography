"""
GAUSSIAN NOISE REMOVAL
"""
import cv2
import numpy as np

# Load image with Gaussian noise
img = cv2.imread('gnoise.png')

# Apply Non-Local Means Denoising
denoised = cv2.fastNlMeansDenoising(img, None, 0.001)

# Show the original and denoised images
cv2.imshow('Noised Image', img)
cv2.imshow('Denoised Image', denoised)
cv2.imwrite('g_null.png', denoised) # gaussian noise is removed
cv2.waitKey(0)
cv2.destroyAllWindows()
