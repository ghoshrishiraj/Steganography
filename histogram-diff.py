"""
HISTOGRAM DIFFERENCE OF TWO IMAGES (RGB)
"""
import cv2
import matplotlib.pyplot as plt
import numpy as np

# Load the two images
image1 = cv2.imread('gnoise.png', 0)
image2 = cv2.imread('g_null.png', 0)

# Calculate histograms
hist1 = cv2.calcHist([image1], [0], None, [256], [0, 256])
hist2 = cv2.calcHist([image2], [0], None, [256], [0, 256])

# Calculate the difference between histograms
hist_diff = abs(hist1 - hist2)

# Create an image from the difference histogram
image_diff = np.zeros_like(image1)
for i, diff_val in enumerate(hist_diff):
    image_diff = np.where(image1 == i, diff_val, image_diff)

# Save the difference image
cv2.imwrite('difference_image.png', image_diff)
# Plot the difference histogram
plt.plot(hist_diff, color='black')
plt.title('Histogram Difference Of Original Data And Extracted Data After Decryption')
plt.xlabel('Pixel Value')
plt.ylabel('Frequency')
plt.show()
