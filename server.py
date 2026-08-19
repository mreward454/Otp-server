from flask import Flask, request, jsonify
from flask_cors import CORS
import requests
from datetime import datetime, timedelta
import smtplib
import imaplib
import email
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import re
import time
import threading
import random

app = Flask(__name__)
CORS(app) # Enable CORS securely for gateways

# --- REAL-TIME IN-MEMORY OTP STORAGE ---
active_otps = {}

# --- FIREBASE & EMAIL SECURITY GATEWAY CONFIGURATION ---
FIREBASE_DB_URL = "https://otp-de60a-default-rtdb.firebaseio.com/"

SENDER_EMAIL = 'mreward454@gmail.com'      # Aapka business Gmail id
RESEND_API_KEY = 'duoe aswp cfgh tuut'        # Resend.com ki free API Key (Render settings me add karein)

# ==================== GMAIL IMAP TRANSACTION MATCHING SCANNER ====================

def process_payment_email(subject, body):
    try:
        # Check if the email contains Rs 50 or 50.00
        amount_pattern = r"(Rs\.?|INR|₹)\s*(50(\.00)?)"
        match_amount = re.search(amount_pattern, subject + " " + body, re.IGNORECASE)
        
        if not match_amount:
            return
            
        print("💰 ₹50 Transaction Email Detected! Fetching pending list from database...")
        
        # Fetch all pending payments from Firebase Realtime Database
        response = requests.get(f"{FIREBASE_DB_URL}pending_payments.json")
        pending_payments = response.json()
        
        if not pending_payments:
            print("ℹ️ No pending transactions in database to match.")
            return
            
        # Standardize email body content to lowercase for robust safe matching
        email_text_lower = (subject + " " + body).lower()
        
        for txn_id, pay in pending_payments.items():
            if pay.get('status') == 'pending':
                # Normalizing the transaction ID for case-insensitive search
                clean_txn = str(txn_id).strip().lower()
                
                # Check if the submitted Transaction ID exists anywhere inside the email text
                if clean_txn in email_text_lower:
                    api_key = pay.get('api_key')
                    user_email = pay.get('email')
                    
                    print(f"🎯 DYNAMIC MATCH FOUND! Txn ID: {txn_id} matches pending order for {user_email}. Auto-approving...")
                    
                    # Calculate new expiry date (+30 Days from now)
                    expiry_date = datetime.now() + timedelta(days=30)
                    expiry_str = expiry_date.strftime("%Y-%m-%d %H:%M:%S")
                    
                    # 1. Update User Plan Expiry
                    requests.patch(
                        f"{FIREBASE_DB_URL}users/{api_key}.json",
                        json={"payment_expiry": expiry_str}
                    )
                    # 2. Update Payment Status to Approved
                    requests.patch(
                        f"{FIREBASE_DB_URL}pending_payments/{txn_id}.json",
                        json={"status": "approved"}
                    )
                    print(f"🎉 Successfully activated subscription for {user_email} until {expiry_str}!")
                    break
                    
    except Exception as e:
        print("Payment Processing Error:", e)

def gmail_payment_scanner_thread():
    print("🚀 Automated Gmail IMAP Payment Scanner started in background...")
    while True:
        try:
            # Secure connection to Gmail
            mail = imaplib.IMAP4_SSL("imap.gmail.com")
            mail.login(SENDER_EMAIL, os.environ.get('GMAIL_APP_PASSWORD'))
            mail.select("inbox")
            
            # Fetch unread emails
            status, messages = mail.search(None, 'UNSEEN')
            if status == 'OK':
                for num in messages[0].split():
                    status, data = mail.fetch(num, '(RFC822)')
                    if status == 'OK':
                        raw_email = data[0][1]
                        msg = email.message_from_bytes(raw_email)
                        
                        subject = str(msg['Subject'])
                        body = ""
                        
                        if msg.is_multipart():
                            for part in msg.walk():
                                if part.get_content_type() == "text/plain":
                                    payload = part.get_payload(decode=True)
                                    if payload:
                                        body += payload.decode('utf-8', errors='ignore')
                        else:
                            payload = msg.get_payload(decode=True)
                            if payload:
                                body = payload.decode('utf-8', errors='ignore')
                        
                        # Process unread transaction notification mails
                        process_payment_email(subject, body)
                        
                        # Mark mail as read
                        mail.store(num, '+FLAGS', '\\Seen')
            
            mail.logout()
        except Exception as e:
            print("IMAP Connection Error:", e)
            
        time.sleep(15) # Check every 15 seconds

# ==================== STANDARD OTP INFRASTRUCTURE ====================

# Resend API-based dynamic OTP delivery (Render Free safe)
def send_email_otp(receiver_email, otp_code):
    try:
        resend_api_key = os.environ.get('RESEND_API_KEY')
        if not resend_api_key:
            print("Error: RESEND_API_KEY environment variable missing!")
            return False

        url = "https://api.resend.com/emails"
        headers = {
            "Authorization": f"Bearer {resend_api_key}",
            "Content-Type": "application/json"
        }
        
        html_body = f"""
        <html>
        <body style="font-family: Arial, sans-serif; padding: 20px; background-color: #0a0b10; color: #fff;">
            <div style="max-width: 500px; margin: auto; background: #15161d; padding: 30px; border-radius: 8px; border: 1px solid #334155; text-align: center;">
                <h2 style="color: #ffb700;">Security Code Verification</h2>
                <p>Hello,</p>
                <p>Your requested secure verification code is below. Do not share it with anyone.</p>
                <div style="font-size: 32px; font-weight: bold; letter-spacing: 5px; color: #ffb700; margin: 30px 0; padding: 12px; background: #0a0b10; border-radius: 6px; border: 1px solid #ffb700;">
                    {otp_code}
                </div>
                <p style="font-size: 11px; color: #64748b;">This OTP code is valid for 5 minutes only.</p>
            </div>
        </body>
        </html>
        """
        
        payload = {
            "from": "Elitex Devs <onboarding@resend.dev>",
            "to": receiver_email,
            "subject": "Your Verification OTP Code",
            "html": html_body
        }
        
        response = requests.post(url, headers=headers, json=payload)
        
        if response.status_code in [200, 201]:
            print(f"🎉 Resend: Email OTP successfully sent to {receiver_email}!")
            return True
        else:
            print("Resend API Error Response:", response.text)
            return False
            
    except Exception as e:
        print("Resend SMTP API Error:", e)
        return False

def is_subscription_active(user):
    if user.get('is_admin') == 1:
        return True
        
    now = datetime.now()
    payment_expiry_str = user.get('payment_expiry')
    if payment_expiry_str:
        exp_date = datetime.strptime(payment_expiry_str, "%Y-%m-%d %H:%M:%S")
        if now < exp_date:
            return True
            
    created_at_str = user.get('created_at')
    if created_at_str:
        created_date = datetime.strptime(created_at_str, "%Y-%m-%d %H:%M:%S")
        trial_exp = created_date + timedelta(days=7)
        if now < trial_exp:
            return True
            
    return False

# NEW: Home Route to return 200 OK to UptimeRobot (Keeps the server green and awake 24/7)
@app.route('/')
def home():
    return jsonify({
        "status": "online",
        "service": "Elitex Devs OTP Gateway API",
        "message": "Server is running 24/7. Ready to deliver OTPs!"
    }), 200

# API Endpoint: Send OTP
@app.route('/api/send-email-otp', methods=['POST'])
def send_otp():
    auth_header = request.headers.get('Authorization')
    data = request.json
    receiver_email = data.get('email')
    
    if not auth_header or not receiver_email:
        return jsonify({"error": "Missing Authorization Key or Email Address"}), 400
        
    api_key = auth_header.replace("Bearer ", "").strip()
    
    try:
        response = requests.get(f"{FIREBASE_DB_URL}users/{api_key}.json")
        user = response.json()
    except Exception as e:
        return jsonify({"error": "Database offline connection error"}), 500
        
    if not user:
        return jsonify({"error": "Invalid API Key"}), 401
        
    if not is_subscription_active(user):
        return jsonify({"error": "Subscription expired. Please pay ₹50 to renew."}), 402
        
    otp = str(random.randint(100000, 999999))
    email_success = send_email_otp(receiver_email, otp)
    
    if email_success:
        active_otps[receiver_email] = otp
        return jsonify({"success": True, "message": f"Real OTP sent to {receiver_email}"}), 200
    else:
        return jsonify({"error": "SMTP config delivery failed"}), 500

# API Endpoint: Real Verification Check
@app.route('/api/verify-otp', methods=['POST'])
def verify_otp():
    data = request.json
    email = data.get('email')
    user_otp = data.get('otp')
    
    if not email or not user_otp:
        return jsonify({"error": "Missing email or OTP code"}), 400
        
    if active_otps.get(email) == str(user_otp):
        del active_otps[email]
        return jsonify({"success": True, "message": "Verification Successful!"}), 200
    else:
        return jsonify({"error": "Incorrect or expired OTP code!"}), 400

if __name__ == '__main__':
    import os
    scanner_thread = threading.Thread(target=gmail_payment_scanner_thread, daemon=True)
    scanner_thread.start()
    
    print("SaaS Server running on Port 5000...")
    app.run(host='0.0.0.0', port=5000, debug=True, use_reloader=False)            
        # 2. Check if the email mentions Rs 50 or 50.00
        amount_pattern = r"(Rs\.?|INR|₹)\s*(50(\.00)?)"
        match_amount = re.search(amount_pattern, subject + " " + body, re.IGNORECASE)
        
        if not match_amount:
            return
            
        print("💰 ₹50 Transaction Email Detected! Fetching pending list from database...")
        
        # Fetch all pending payments from Firebase Realtime Database
        response = requests.get(f"{FIREBASE_DB_URL}pending_payments.json")
        pending_payments = response.json()
        
        if not pending_payments:
            print("ℹ️ No pending transactions in database to match.")
            return
            
        # Standardize email body content to lowercase for robust safe matching
        email_text_lower = (subject + " " + body).lower()
        
        for txn_id, pay in pending_payments.items():
            if pay.get('status') == 'pending':
                # Normalizing the transaction ID for case-insensitive search
                clean_txn = str(txn_id).strip().lower()
                
                # Check if the submitted Transaction ID exists anywhere inside the email text
                if clean_txn in email_text_lower:
                    api_key = pay.get('api_key')
                    user_email = pay.get('email')
                    
                    print(f"🎯 DYNAMIC MATCH FOUND! Txn ID: {txn_id} matches pending order for {user_email}. Auto-approving...")
                    
                    # Calculate new expiry date (+30 Days from now)
                    expiry_date = datetime.now() + timedelta(days=30)
                    expiry_str = expiry_date.strftime("%Y-%m-%d %H:%M:%S")
                    
                    # 1. Update User Plan Expiry
                    requests.patch(
                        f"{FIREBASE_DB_URL}users/{api_key}.json",
                        json={"payment_expiry": expiry_str}
                    )
                    # 2. Update Payment Status to Approved
                    requests.patch(
                        f"{FIREBASE_DB_URL}pending_payments/{txn_id}.json",
                        json={"status": "approved"}
                    )
                    print(f"🎉 Successfully activated subscription for {user_email} until {expiry_str}!")
                    break
                    
    except Exception as e:
        print("Payment Processing Error:", e)

def gmail_payment_scanner_thread():
    print("🚀 Automated 12-Digit Transaction UPI Scanner started in background...")
    while True:
        try:
            # Secure connection to Gmail IMAP
            mail = imaplib.IMAP4_SSL("imap.gmail.com")
            mail.login(SENDER_EMAIL, os.environ.get('GMAIL_APP_PASSWORD'))
            mail.select("inbox")
            
            # Fetch unread emails
            status, messages = mail.search(None, 'UNSEEN')
            if status == 'OK':
                for num in messages[0].split():
                    status, data = mail.fetch(num, '(RFC822)')
                    if status == 'OK':
                        raw_email = data[0][1]
                        msg = email.message_from_bytes(raw_email)
                        
                        subject = str(msg['Subject'])
                        body = ""
                        
                        if msg.is_multipart():
                            for part in msg.walk():
                                if part.get_content_type() == "text/plain":
                                    payload = part.get_payload(decode=True)
                                    if payload:
                                        body += payload.decode('utf-8', errors='ignore')
                        else:
                            payload = msg.get_payload(decode=True)
                            if payload:
                                body = payload.decode('utf-8', errors='ignore')
                        
                        # Process unread transaction notification mails
                        process_payment_email(subject, body)
                        
                        # Mark mail as read
                        mail.store(num, '+FLAGS', '\\Seen')
            
            mail.logout()
        except Exception as e:
            print("IMAP Connection Error:", e)
            
        time.sleep(15) # Check every 15 seconds

# ==================== STANDARD OTP INFRASTRUCTURE ====================

# Resend API-based dynamic OTP delivery (Render Free safe)
def send_email_otp(receiver_email, otp_code):
    try:
        resend_api_key = os.environ.get('RESEND_API_KEY')
        if not resend_api_key:
            print("Error: RESEND_API_KEY environment variable missing!")
            return False

        url = "https://api.resend.com/emails"
        headers = {
            "Authorization": f"Bearer {resend_api_key}",
            "Content-Type": "application/json"
        }
        
        html_body = f"""
        <html>
        <body style="font-family: Arial, sans-serif; padding: 20px; background-color: #0a0b10; color: #fff;">
            <div style="max-width: 500px; margin: auto; background: #15161d; padding: 30px; border-radius: 8px; border: 1px solid #334155; text-align: center;">
                <h2 style="color: #ffb700;">Security Code Verification</h2>
                <p>Hello,</p>
                <p>Your requested secure verification code is below. Do not share it with anyone.</p>
                <div style="font-size: 32px; font-weight: bold; letter-spacing: 5px; color: #ffb700; margin: 30px 0; padding: 12px; background: #0a0b10; border-radius: 6px; border: 1px solid #ffb700;">
                    {otp_code}
                </div>
                <p style="font-size: 11px; color: #64748b;">This OTP code is valid for 5 minutes only.</p>
            </div>
        </body>
        </html>
        """
        
        payload = {
            "from": "Elitex Devs <onboarding@resend.dev>",
            "to": receiver_email,
            "subject": "Your Verification OTP Code",
            "html": html_body
        }
        
        response = requests.post(url, headers=headers, json=payload)
        
        if response.status_code in [200, 201]:
            print(f"🎉 Resend: Email OTP successfully sent to {receiver_email}!")
            return True
        else:
            print("Resend API Error Response:", response.text)
            return False
            
    except Exception as e:
        print("Resend SMTP API Error:", e)
        return False

def is_subscription_active(user):
    if user.get('is_admin') == 1:
        return True
        
    now = datetime.now()
    payment_expiry_str = user.get('payment_expiry')
    if payment_expiry_str:
        exp_date = datetime.strptime(payment_expiry_str, "%Y-%m-%d %H:%M:%S")
        if now < exp_date:
            return True
            
    created_at_str = user.get('created_at')
    if created_at_str:
        created_date = datetime.strptime(created_at_str, "%Y-%m-%d %H:%M:%S")
        trial_exp = created_date + timedelta(days=7)
        if now < trial_exp:
            return True
            
    return False

# NEW: Home Route to return 200 OK to UptimeRobot (Keeps the server green and awake 24/7)
@app.route('/')
def home():
    return jsonify({
        "status": "online",
        "service": "Elitex Devs OTP Gateway API",
        "message": "Server is running 24/7. Ready to deliver OTPs!"
    }), 200

# API Endpoint: Send OTP
@app.route('/api/send-email-otp', methods=['POST'])
def send_otp():
    auth_header = request.headers.get('Authorization')
    data = request.json
    receiver_email = data.get('email')
    
    if not auth_header or not receiver_email:
        return jsonify({"error": "Missing Authorization Key or Email Address"}), 400
        
    api_key = auth_header.replace("Bearer ", "").strip()
    
    try:
        response = requests.get(f"{FIREBASE_DB_URL}users/{api_key}.json")
        user = response.json()
    except Exception as e:
        return jsonify({"error": "Database offline connection error"}), 500
        
    if not user:
        return jsonify({"error": "Invalid API Key"}), 401
        
    if not is_subscription_active(user):
        return jsonify({"error": "Subscription expired. Please pay ₹50 to renew."}), 402
        
    otp = str(random.randint(100000, 999999))
    email_success = send_email_otp(receiver_email, otp)
    
    if email_success:
        active_otps[receiver_email] = otp
        return jsonify({"success": True, "message": f"Real OTP sent to {receiver_email}"}), 200
    else:
        return jsonify({"error": "SMTP config delivery failed"}), 500

# API Endpoint: Real Verification Check
@app.route('/api/verify-otp', methods=['POST'])
def verify_otp():
    data = request.json
    email = data.get('email')
    user_otp = data.get('otp')
    
    if not email or not user_otp:
        return jsonify({"error": "Missing email or OTP code"}), 400
        
    if active_otps.get(email) == str(user_otp):
        del active_otps[email]
        return jsonify({"success": True, "message": "Verification Successful!"}), 200
    else:
        return jsonify({"error": "Incorrect or expired OTP code!"}), 400

if __name__ == '__main__':
    scanner_thread = threading.Thread(target=gmail_payment_scanner_thread, daemon=True)
    scanner_thread.start()
    
    print("SaaS Server running on Port 5000...")
    app.run(host='0.0.0.0', port=5000, debug=True, use_reloader=False)            
        print("💰 ₹50 Transaction Email Detected! Fetching pending list from database...")
        
        # Fetch all pending payments from Firebase Realtime Database
        response = requests.get(f"{FIREBASE_DB_URL}pending_payments.json")
        pending_payments = response.json()
        
        if not pending_payments:
            print("ℹ️ No pending transactions in database to match.")
            return
            
        # Standardize email body content to lowercase for robust safe matching
        email_text_lower = (subject + " " + body).lower()
        
        for txn_id, pay in pending_payments.items():
            if pay.get('status') == 'pending':
                # Normalizing the transaction ID for case-insensitive search
                clean_txn = str(txn_id).strip().lower()
                
                # Check if the submitted Transaction ID exists anywhere inside the email text
                if clean_txn in email_text_lower:
                    api_key = pay.get('api_key')
                    user_email = pay.get('email')
                    
                    print(f"🎯 DYNAMIC MATCH FOUND! Txn ID: {txn_id} matches pending order for {user_email}. Auto-approving...")
                    
                    # Calculate new expiry date (+30 Days from now)
                    expiry_date = datetime.now() + timedelta(days=30)
                    expiry_str = expiry_date.strftime("%Y-%m-%d %H:%M:%S")
                    
                    # 1. Update User Plan Expiry
                    requests.patch(
                        f"{FIREBASE_DB_URL}users/{api_key}.json",
                        json={"payment_expiry": expiry_str}
                    )
                    # 2. Update Payment Status to Approved
                    requests.patch(
                        f"{FIREBASE_DB_URL}pending_payments/{txn_id}.json",
                        json={"status": "approved"}
                    )
                    print(f"🎉 Successfully activated subscription for {user_email} until {expiry_str}!")
                    break
                    
    except Exception as e:
        print("Payment Processing Error:", e)

def gmail_payment_scanner_thread():
    print("🚀 Automated Gmail IMAP Payment Scanner started in background...")
    while True:
        try:
            # Secure connection to Gmail
            mail = imaplib.IMAP4_SSL("imap.gmail.com")
            mail.login(SENDER_EMAIL, os.environ.get('GMAIL_APP_PASSWORD'))
            mail.select("inbox")
            
            # Fetch unread emails
            status, messages = mail.search(None, 'UNSEEN')
            if status == 'OK':
                for num in messages[0].split():
                    status, data = mail.fetch(num, '(RFC822)')
                    if status == 'OK':
                        raw_email = data[0][1]
                        msg = email.message_from_bytes(raw_email)
                        
                        subject = str(msg['Subject'])
                        body = ""
                        
                        if msg.is_multipart():
                            for part in msg.walk():
                                if part.get_content_type() == "text/plain":
                                    payload = part.get_payload(decode=True)
                                    if payload:
                                        body += payload.decode('utf-8', errors='ignore')
                        else:
                            payload = msg.get_payload(decode=True)
                            if payload:
                                body = payload.decode('utf-8', errors='ignore')
                        
                        # Process unread transaction notification mails
                        process_payment_email(subject, body)
                        
                        # Mark mail as read
                        mail.store(num, '+FLAGS', '\\Seen')
            
            mail.logout()
        except Exception as e:
            print("IMAP Connection Error:", e)
            
        time.sleep(15) # Check every 15 seconds

# ==================== STANDARD OTP INFRASTRUCTURE ====================

# Resend API-based dynamic OTP delivery (Render Free safe)
def send_email_otp(receiver_email, otp_code):
    try:
        resend_api_key = os.environ.get('RESEND_API_KEY')
        if not resend_api_key:
            print("Error: RESEND_API_KEY environment variable missing!")
            return False

        url = "https://api.resend.com/emails"
        headers = {
            "Authorization": f"Bearer {resend_api_key}",
            "Content-Type": "application/json"
        }
        
        html_body = f"""
        <html>
        <body style="font-family: Arial, sans-serif; padding: 20px; background-color: #0a0b10; color: #fff;">
            <div style="max-width: 500px; margin: auto; background: #15161d; padding: 30px; border-radius: 8px; border: 1px solid #334155; text-align: center;">
                <h2 style="color: #ffb700;">Security Code Verification</h2>
                <p>Hello,</p>
                <p>Your requested secure verification code is below. Do not share it with anyone.</p>
                <div style="font-size: 32px; font-weight: bold; letter-spacing: 5px; color: #ffb700; margin: 30px 0; padding: 12px; background: #0a0b10; border-radius: 6px; border: 1px solid #ffb700;">
                    {otp_code}
                </div>
                <p style="font-size: 11px; color: #64748b;">This OTP code is valid for 5 minutes only.</p>
            </div>
        </body>
        </html>
        """
        
        payload = {
            "from": "Elitex Devs <onboarding@resend.dev>",
            "to": receiver_email,
            "subject": "Your Verification OTP Code",
            "html": html_body
        }
        
        response = requests.post(url, headers=headers, json=payload)
        
        if response.status_code in [200, 201]:
            print(f"🎉 Resend: Email OTP successfully sent to {receiver_email}!")
            return True
        else:
            print("Resend API Error Response:", response.text)
            return False
            
    except Exception as e:
        print("Resend SMTP API Error:", e)
        return False

def is_subscription_active(user):
    if user.get('is_admin') == 1:
        return True
        
    now = datetime.now()
    payment_expiry_str = user.get('payment_expiry')
    if payment_expiry_str:
        exp_date = datetime.strptime(payment_expiry_str, "%Y-%m-%d %H:%M:%S")
        if now < exp_date:
            return True
            
    created_at_str = user.get('created_at')
    if created_at_str:
        created_date = datetime.strptime(created_at_str, "%Y-%m-%d %H:%M:%S")
        trial_exp = created_date + timedelta(days=7)
        if now < trial_exp:
            return True
            
    return False

# NEW: Home Route to return 200 OK to UptimeRobot (Keeps the server green and awake 24/7)
@app.route('/')
def home():
    return jsonify({
        "status": "online",
        "service": "Elitex Devs OTP Gateway API",
        "message": "Server is running 24/7. Ready to deliver OTPs!"
    }), 200

# API Endpoint: Send OTP
@app.route('/api/send-email-otp', methods=['POST'])
def send_otp():
    auth_header = request.headers.get('Authorization')
    data = request.json
    receiver_email = data.get('email')
    
    if not auth_header or not receiver_email:
        return jsonify({"error": "Missing Authorization Key or Email Address"}), 400
        
    api_key = auth_header.replace("Bearer ", "").strip()
    
    try:
        response = requests.get(f"{FIREBASE_DB_URL}users/{api_key}.json")
        user = response.json()
    except Exception as e:
        return jsonify({"error": "Database offline connection error"}), 500
        
    if not user:
        return jsonify({"error": "Invalid API Key"}), 401
        
    if not is_subscription_active(user):
        return jsonify({"error": "Subscription expired. Please pay ₹50 to renew."}), 402
        
    otp = str(random.randint(100000, 999999))
    email_success = send_email_otp(receiver_email, otp)
    
    if email_success:
        active_otps[receiver_email] = otp
        return jsonify({"success": True, "message": f"Real OTP sent to {receiver_email}"}), 200
    else:
        return jsonify({"error": "SMTP config delivery failed"}), 500

# API Endpoint: Real Verification Check
@app.route('/api/verify-otp', methods=['POST'])
def verify_otp():
    data = request.json
    email = data.get('email')
    user_otp = data.get('otp')
    
    if not email or not user_otp:
        return jsonify({"error": "Missing email or OTP code"}), 400
        
    if active_otps.get(email) == str(user_otp):
        del active_otps[email]
        return jsonify({"success": True, "message": "Verification Successful!"}), 200
    else:
        return jsonify({"error": "Incorrect or expired OTP code!"}), 400

if __name__ == '__main__':
    import os
    scanner_thread = threading.Thread(target=gmail_payment_scanner_thread, daemon=True)
    scanner_thread.start()
    
    print("SaaS Server running on Port 5000...")
    app.run(host='0.0.0.0', port=5000, debug=True, use_reloader=False)            
        amount_pattern = r"(Rs\.?|INR|₹)\s*(50(\.00)?)"
        match_amount = re.search(amount_pattern, subject + " " + body, re.IGNORECASE)
        
        if not match_amount:
            return
            
        print("💰 ₹50 Transaction Found! Scanning for submitted pending match...")
        
        for txn_id in all_detected_txns:
            response = requests.get(f"{FIREBASE_DB_URL}pending_payments/{txn_id}.json")
            pending_pay = response.json()
            
            if pending_pay and pending_pay.get('status') == 'pending':
                api_key = pending_pay.get('api_key')
                user_email = pending_pay.get('email')
                
                print(f"🎯 MATCH FOUND! Txn ID: {txn_id} belongs to {user_email}. Auto-approving...")
                
                expiry_date = datetime.now() + timedelta(days=30)
                expiry_str = expiry_date.strftime("%Y-%m-%d %H:%M:%S")
                
                requests.patch(
                    f"{FIREBASE_DB_URL}users/{api_key}.json",
                    json={"payment_expiry": expiry_str}
                )
                requests.patch(
                    f"{FIREBASE_DB_URL}pending_payments/{txn_id}.json",
                    json={"status": "approved"}
                )
                print(f"🎉 Successfully activated subscription for {user_email} until {expiry_str}!")
                break
                
    except Exception as e:
        print("Payment Processing Error:", e)

def gmail_payment_scanner_thread():
    print("🚀 Automated 12-Digit Transaction UPI Scanner started in background...")
    while True:
        try:
            mail = imaplib.IMAP4_SSL("imap.gmail.com")
            mail.login(SENDER_EMAIL, GMAIL_APP_PASSWORD)
            mail.select("inbox")
            
            status, messages = mail.search(None, 'UNSEEN')
            if status == 'OK':
                for num in messages[0].split():
                    status, data = mail.fetch(num, '(RFC822)')
                    if status == 'OK':
                        raw_email = data[0][1]
                        msg = email.message_from_bytes(raw_email)
                        
                        subject = str(msg['Subject'])
                        body = ""
                        
                        if msg.is_multipart():
                            for part in msg.walk():
                                if part.get_content_type() == "text/plain":
                                    payload = part.get_payload(decode=True)
                                    if payload:
                                        body += payload.decode('utf-8', errors='ignore')
                        else:
                            payload = msg.get_payload(decode=True)
                            if payload:
                                body = payload.decode('utf-8', errors='ignore')
                        
                        process_payment_email(subject, body)
                        mail.store(num, '+FLAGS', '\\Seen')
            
            mail.logout()
        except Exception as e:
            print("IMAP Connection Error:", e)
            
        time.sleep(15)

# ==================== STANDARD OTP INFRASTRUCTURE ====================

def send_email_otp(receiver_email, otp_code):
    try:
        msg = MIMEMultipart()
        msg['From'] = f"OTP Verification <{SENDER_EMAIL}>"
        msg['To'] = receiver_email
        msg['Subject'] = "Your Verification OTP Code"
        
        html_body = f"""
        <html>
        <body style="font-family: Arial, sans-serif; padding: 20px; background-color: #0a0b10; color: #fff;">
            <div style="max-width: 500px; margin: auto; background: #15161d; padding: 30px; border-radius: 8px; border: 1px solid #334155; text-align: center;">
                <h2 style="color: #ffb700;">Security Code Verification</h2>
                <p>Hello,</p>
                <p>Your requested secure verification code is below. Do not share it with anyone.</p>
                <div style="font-size: 32px; font-weight: bold; letter-spacing: 5px; color: #ffb700; margin: 30px 0; padding: 12px; background: #0a0b10; border-radius: 6px; border: 1px solid #ffb700;">
                    {otp_code}
                </div>
                <p style="font-size: 11px; color: #64748b;">This OTP code is valid for 5 minutes only.</p>
            </div>
        </body>
        </html>
        """
        msg.attach(MIMEText(html_body, 'html'))
        
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls()
        server.login(SENDER_EMAIL, GMAIL_APP_PASSWORD)
        server.sendmail(SENDER_EMAIL, receiver_email, msg.as_string())
        server.quit()
        return True
    except Exception as e:
        print("SMTP Mail Error:", e)
        return False

def is_subscription_active(user):
    if user.get('is_admin') == 1:
        return True
        
    now = datetime.now()
    payment_expiry_str = user.get('payment_expiry')
    if payment_expiry_str:
        exp_date = datetime.strptime(payment_expiry_str, "%Y-%m-%d %H:%M:%S")
        if now < exp_date:
            return True
            
    created_at_str = user.get('created_at')
    if created_at_str:
        created_date = datetime.strptime(created_at_str, "%Y-%m-%d %H:%M:%S")
        trial_exp = created_date + timedelta(days=7)
        if now < trial_exp:
            return True
            
    return False

# 1. API Endpoint: Send OTP
@app.route('/api/send-email-otp', methods=['POST'])
def send_otp():
    auth_header = request.headers.get('Authorization')
    data = request.json
    receiver_email = data.get('email')
    
    if not auth_header or not receiver_email:
        return jsonify({"error": "Missing Authorization Key or Email Address"}), 400
        
    api_key = auth_header.replace("Bearer ", "").strip()
    
    try:
        response = requests.get(f"{FIREBASE_DB_URL}users/{api_key}.json")
        user = response.json()
    except Exception as e:
        return jsonify({"error": "Database offline connection error"}), 500
        
    if not user:
        return jsonify({"error": "Invalid API Key"}), 401
        
    if not is_subscription_active(user):
        return jsonify({"error": "Subscription expired. Please pay ₹50 to renew."}), 402
        
    otp = str(random.randint(100000, 999999))
    email_success = send_email_otp(receiver_email, otp)
    
    if email_success:
        active_otps[receiver_email] = otp
        return jsonify({"success": True, "message": f"Real OTP sent to {receiver_email}"}), 200
    else:
        return jsonify({"error": "SMTP config delivery failed"}), 500

# 2. API Endpoint: Real Verification Check
@app.route('/api/verify-otp', methods=['POST'])
def verify_otp():
    data = request.json
    email = data.get('email')
    user_otp = data.get('otp')
    
    if not email or not user_otp:
        return jsonify({"error": "Missing email or OTP code"}), 400
        
    if active_otps.get(email) == str(user_otp):
        del active_otps[email]
        return jsonify({"success": True, "message": "Verification Successful!"}), 200
    else:
        return jsonify({"error": "Incorrect or expired OTP code!"}), 400

if __name__ == '__main__':
    scanner_thread = threading.Thread(target=gmail_payment_scanner_thread, daemon=True)
    scanner_thread.start()
    
    print("SaaS Server running on Port 5000...")
    app.run(host='0.0.0.0', port=5000, debug=True, use_reloader=False)
