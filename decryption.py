"""
This file is for decryption purposes

"""
import random
import cv2
import numpy as np

def decrypt():
    # Encrypted image
    img = cv2.imread('g_null.png')
    width = img.shape[0]
    height = img.shape[1]
    #img1 = cv2.resize(img1, (img2.shape[1], img2.shape[0]))

    # img1 and img2 are two blank images
    img1 = np.zeros((width, height, 3), np.uint8)
    img2 = np.zeros((width, height, 3), np.uint8)
    #img1 = cv2.resize(img1, (img2.shape[1], img2.shape[0]))

    for i in range(width):
        for j in range(height):
            for l in range(3):
                v1 = format(img[i][j][l], '08b')
                v2 = v1[:4] + chr(random.randint(0, 1) + 48) * 4
                v3 = v1[4:] + chr(random.randint(0, 1) + 48) * 4

                # Appending data to img1 and img2
                img1[i][j][l] = int(v2, 2)
                img2[i][j][l] = int(v3, 2)

    cv2.imwrite('gmessage.png', img2) # gmessage = decryption after gaussian noise removal (lab picture)
    #cv2.imwrite('decryp.png', img1)
    cv2.imshow('decrypted cover image', img1)
    cv2.imshow('Final Output', img2)
    cv2.waitKey(0)
    cv2.destroyAllWindows()

# Driver's code
decrypt()
