import pickle


def load_session(raw_cookie: bytes):
    return pickle.loads(raw_cookie)
