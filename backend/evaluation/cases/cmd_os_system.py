import os


def compress(filename):
    os.system("gzip -9 " + filename)
