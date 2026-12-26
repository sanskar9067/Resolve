import os
import smtplib
from email.message import EmailMessage


def send_code(email, code):
    sender = os.environ["GOOGLE_APP_EMAIL"]
    message = EmailMessage()
    message["From"] = sender
    message["To"] = email
    message["Subject"] = "Your Resolve verification code"
    message.set_content(f"Your code is {code}. It expires in five minutes.")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=12) as mail:
        mail.login(sender, os.environ["GOOGLE_APP_PASSWORD"])
        mail.send_message(message)
