from math import log10, sqrt
import cv2
import numpy as np

"""
PSNR (Peak Signal-to-Noise Ratio) is a commonly used metric 
in image processing to measure the quality of a compressed or reconstructed 
image compared to its original version.
"""

"""
The formula to calculate PSNR is as follows:
PSNR = 20 * log10(MAX) - 10 * log10(MSE)
Where:
MAX = the maximum possible pixel value (e.g., 255 for 8-bit images).
MSE (Mean Squared Error) = the average of the squared differences between corresponding 
pixels in the original and compressed/reconstructed images.
"""

def PSNR(original, compressed):
    mse = np.mean((original - compressed) ** 2)
    if (mse == 0):  # MSE is zero means no noise is present in the signal .
        # Therefore PSNR have no importance.
        return 100
    max_pixel = 255.0
    psnr = 20 * log10(max_pixel / sqrt(mse))
    return psnr


def main():
    original = cv2.imread("lab.png")
    compressed = cv2.imread("extracted.png", 1)
    value = PSNR(original, compressed)
    print(f"PSNR value is {value} dB") # Higher PSNR values indicate better image quality.


if __name__ == "__main__":
    main()

"""
The PSNR value is expressed in decibels (dB) and represents the ratio between 
the maximum possible power of a signal (in this case, the original image) and 
the power of the difference between the original and compressed/reconstructed images.
"""