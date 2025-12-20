"""
HISTOGRAM PERCENTAGE DIFFERENCE (GRAYSCALE)
"""
import cv2
import numpy as np

def histogram_diff_percentage(image1, image2):
    # Load the two images
    img1 = cv2.imread(image1, cv2.IMREAD_GRAYSCALE)
    img2 = cv2.imread(image2, cv2.IMREAD_GRAYSCALE)

    # Calculate histograms
    hist1 = cv2.calcHist([img1], [0], None, [256], [0, 256])
    hist2 = cv2.calcHist([img2], [0], None, [256], [0, 256])

    # Normalize histograms
    hist1 /= hist1.sum()
    hist2 /= hist2.sum()

    # Calculate absolute difference
    diff = np.abs(hist1 - hist2)

    # Calculate sum of absolute differences
    diff_sum = np.sum(diff)

    # Calculate maximum possible difference
    max_diff = np.sqrt(2)

    # Calculate difference percentage
    percentage = (diff_sum / max_diff) * 100

    return percentage

# Example usage
image1_path = 'extracted.png'
image2_path = 'lab.png'
percentage_diff = histogram_diff_percentage(image1_path, image2_path)
print(f"Histogram difference percentage: {percentage_diff}%")