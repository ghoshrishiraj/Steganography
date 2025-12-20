"""
number of zero and non-zero pixels
"""
import cv2

# Load the two images
image1 = cv2.imread('lab.png')
image2 = cv2.imread('extracted.png')

# Subtract the pixel values of the images
diff = cv2.subtract(image1, image2)

# Convert the difference image to grayscale
gray_diff = cv2.cvtColor(diff, cv2.COLOR_BGR2GRAY)

# Count the number of zero pixels
num_zero_pixels = cv2.countNonZero(gray_diff)

# Count the number of non-zero pixels
num_non_zero_pixels = gray_diff.size - num_zero_pixels

# Print the results
print("Number of zero pixels:", num_zero_pixels)
print("Number of non-zero pixels:", num_non_zero_pixels)

