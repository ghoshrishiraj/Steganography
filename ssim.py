import cv2
import numpy as np

# Load the two images
img1 = cv2.imread('lab.png', cv2.IMREAD_GRAYSCALE)
img2 = cv2.imread('extracted.png', cv2.IMREAD_GRAYSCALE)

# Calculate the mean and variance of the images
mean1, var1 = cv2.meanStdDev(img1)
mean2, var2 = cv2.meanStdDev(img2)

# Compute the covariance and cross-covariance
covar = np.cov(img1.flatten(), img2.flatten())[0, 1]
cross_covar = covar

# Constants for SSIM calculation
c1 = (0.01 * 255) ** 2
c2 = (0.03 * 255) ** 2

# SSIM formula
ssim_value = ((2 * mean1 * mean2 + c1) * (2 * cross_covar + c2)) / \
             ((mean1 ** 2 + mean2 ** 2 + c1) * (var1 ** 2 + var2 ** 2 + c2))

# Print the SSIM value
print('The SSIM value between the two images is:', ssim_value)

"""
SSIM stands for Structural Similarity Index Measure, 
and it is a method used to assess the similarity between two images. 
It is widely used in the field of image processing and quality assessment.
SSIM measures how similar these two images are by 
considering three main components: luminance, contrast, and structure.
"""