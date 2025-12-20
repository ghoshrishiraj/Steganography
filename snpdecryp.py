"""
Decryption of image after introducing salt and pepper noise
"""
import cv2
import numpy as np

# Load image
img = cv2.imread('snoise.png') # snoise = with noise



# Remove Salt and Pepper Noise using Median Filter
kernel_size = 3
median = cv2.medianBlur(img, kernel_size)

# Display results
cv2.imshow("Noised Image", img)
cv2.imshow("Noise Removed Image", median)
cv2.imwrite("s_null.png", median) # s_null = noise is removed
cv2.waitKey(0)
cv2.destroyAllWindows()
