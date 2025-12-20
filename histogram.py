"""
HISTOGRAM Includes:
1. cover image
2. secret image
3. encrypted image
4. extracted image
"""

import cv2
import numpy as np
from matplotlib import pyplot as plt

# Load the four images in grayscale
img6 = cv2.imread('lena.png', 0)
img7 = cv2.imread('lab.png', 0)
img8 = cv2.imread('encryp.png', 0)
img9 = cv2.imread('extracted.png', 0)

# Calculate the histograms using OpenCV's built-in function
hist1,bins1 = np.histogram(img6.ravel(),256,[0,256])
hist2,bins2 = np.histogram(img7.ravel(),256,[0,256])
hist3,bins3 = np.histogram(img8.ravel(),256,[0,256])
hist4,bins4 = np.histogram(img9.ravel(),256,[0,256])

# Plot the histograms using matplotlib
plt.figure(figsize=(10,8))

plt.subplot(2,2,1)
plt.hist(img6.ravel(),256,[0,256])
plt.xlabel('Pixel Value')
plt.ylabel('Frequency')
plt.title('Cover')

plt.subplot(2,2,2)
plt.hist(img7.ravel(),256,[0,256])
plt.xlabel('Pixel Value')
plt.ylabel('Frequency')
plt.title(' Data')

plt.subplot(2,2,3)
plt.hist(img8.ravel(),256,[0,256])
plt.xlabel('Pixel Value')
plt.ylabel('Frequency')
plt.title('Encrypted')

plt.subplot(2,2,4)
plt.hist(img9.ravel(),256,[0,256])
plt.xlabel('Pixel Value')
plt.ylabel('Frequency')
plt.title('Extracted')

plt.tight_layout()
plt.show()