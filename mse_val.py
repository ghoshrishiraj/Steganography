"""
MSE VALUE
"""
import cv2
import numpy as np

# Load the two images
img1 = cv2.imread('lab.png')
img2 = cv2.imread('extracted.png')

# Calculate the MSE between the two images
mse = np.mean((img1 - img2)**2)

# Print the MSE value
print("The MSE between the two images is:", mse)

"""
MSE stands for Mean Squared Error,
and it is a measure used to evaluate the performance of a predictive model.
It is commonly used in the field of statistics and machine learning.
"""