from flask import Flask
import socket
import os

app = Flask(__name__)

@app.route("/")
def home():
    message = os.environ.get("APP_MESSAGE", "Hello from Kubernetes!")
    return f"{message} Pod: {socket.gethostname()}\n"

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
