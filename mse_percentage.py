"""
MSE PERCENTAGE
"""

import cv2
import numpy as np

# Load the two colored images
image1 = cv2.imread('lab.png')
image2 = cv2.imread('smessage.png')

# Convert the images to grayscale
gray_image1 = cv2.cvtColor(image1, cv2.COLOR_BGR2GRAY)
gray_image2 = cv2.cvtColor(image2, cv2.COLOR_BGR2GRAY)

# Calculate the MSE
"""
A lower MSE indicates that the predictions are closer to the actual values, 
suggesting better performance of the model.
"""
mse = np.mean((gray_image1 - gray_image2) ** 2)

# Calculate the maximum possible MSE
max_mse = np.max(gray_image1) ** 2

# Calculate the MSE percentage
mse_percentage = (mse / max_mse) * 100

print(f"MSE Percentage: {mse_percentage}%")
