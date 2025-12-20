"""
salt and pepper introduction
"""
import cv2
import numpy as np

def add_salt_and_pepper_noise(image, noise_amount):
    h, w = image.shape[:2]
    noisy_image = np.copy(image)

    num_pixels = int(noise_amount * h * w)
    for _ in range(num_pixels):
        x = np.random.randint(0, w)
        y = np.random.randint(0, h)
        if np.random.rand() < 0.5:
            noisy_image[y, x] = 0  # Add salt noise (pure black)
        else:
            noisy_image[y, x] = 255  # Add pepper noise (pure white)

    return noisy_image

# Load the image
img7 = cv2.imread('encryp.png')
#image_path = 'path_to_your_image.jpg'
#image = cv2.imread(img7, cv2.IMREAD_GRAYSCALE)

# Add salt and pepper noise
noise_amount = 0.01  # Percentage of pixels to be affected (adjust as desired)
noisy_image = add_salt_and_pepper_noise(img7, noise_amount)

# Display the original and noisy image
cv2.imshow('Before Noise', img7)
cv2.imwrite('snoise.png',noisy_image)
cv2.imshow('Noised Image', noisy_image)
cv2.waitKey(0)
cv2.destroyAllWindows()

