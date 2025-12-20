import cv2
import numpy as np
import random
from matplotlib import pyplot as plt


# Encryption function
def encrypt():
    # img1 and img2 are the
    # two input images
    img1 = cv2.imread('lena.png')
    img2 = cv2.imread('lab.png')
    # Get the shape of the image

    # Resize img2 to match img1
    img1 = cv2.resize(img1, (img2.shape[1], img2.shape[0]))
    #img2 = cv2.resize(img2, (img2_original.shape[1], img2_original.shape[0]))
    # Store the original dimensions of img2
    #img2_original_shape = img2.shape

    for i in range(img2.shape[0]):
        for j in range(img2.shape[1]):
            for l in range(3):
                # v1 and v2 are 8-bit pixel values
                # of img1 and img2 respectively
                v1 = format(img1[i][j][l], '08b')
                v2 = format(img2[i][j][l], '08b')

                # Taking 4 MSBs of each image
                v3 = v1[:4] + v2[:4]

                img1[i][j][l] = int(v3, 2)
            #img2 = cv2.resize(img2, (img2_original_shape[1], img2_original_shape[0]))

    cv2.imwrite('encryp.png', img1)

# Decryption function
def decrypt():
    # Encrypted image
    img = cv2.imread('encryp.png')
    width = img.shape[0]
    height = img.shape[1]

    # img1 and img2 are two blank images
    img1 = np.zeros((width, height, 3), np.uint8)
    img2 = np.zeros((width, height, 3), np.uint8)

    for i in range(width):
        for j in range(height):
            for l in range(3):
                v1 = format(img[i][j][l], '08b')
                v2 = v1[:4] + chr(random.randint(0, 1) + 48) * 4
                v3 = v1[4:] + chr(random.randint(0, 1) + 48) * 4

                # Appending data to img1 and img2
                img1[i][j][l] = int(v2, 2)
                img2[i][j][l] = int(v3, 2)

    # Resize img2 to match original image dimensions
    #img2 = cv2.resize(img2, (img2.shape[1], img2.shape[0]))
    #img2 = cv2.resize(img2, (img2_original.shape[1], img2_original.shape[0]))

    # These are two images produced from
    # the encrypted image
    cv2.imwrite('decryp.png', img1)
    cv2.imwrite('extracted.png', img2)
    cv2.imshow('extracted',img2)
    cv2.waitKey(0)
    cv2.destroyAllWindows()

# Driver's code
encrypt()
decrypt()
