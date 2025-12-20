"""
This file is for encryption purposes

"""

import cv2
import numpy as np
import random
from matplotlib import pyplot as plt

# Encryption function
def encrypt():
    # img1 and img2 are the two input images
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

    cv2.imwrite('encry.png', img1)
    cv2.imshow('Encypted Image', img1)
    cv2.waitKey(0)
    cv2.destroyAllWindows()
encrypt()
