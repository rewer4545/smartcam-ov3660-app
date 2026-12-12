"""Outbound SMS alerts configured by the owner. An API acknowledgement can still precede delivery."""
import base64
import json
import os
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

class Sms:
    def __init__(self, sid, token, destination, sender, service):
        self.sid, self.token, self.destination = sid, token, destination
        self.sender, self.service = sender, service

    @classmethod
    def configured(cls):
        values = [os.getenv(k,"").strip() for k in ("TWILIO_ACCOUNT_SID","TWILIO_AUTH_TOKEN",
                  "SMS_TO","TWILIO_FROM","TWILIO_MESSAGING_SERVICE_SID")]
        if not any(values):
            return None
        sid, token, destination, sender, service = values
        if not re.fullmatch(r"AC[0-9a-fA-F]{32}",sid) or not token or not re.fullmatch(r"\+[1-9]\d{6,14}",destination):
            raise ValueError("Check TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and SMS_TO (+ country code).")
        if bool(sender)==bool(service) or (service and not re.fullmatch(r"MG[0-9a-fA-F]{32}",service)):
            raise ValueError("Set exactly one registered TWILIO_FROM or TWILIO_MESSAGING_SERVICE_SID.")
        return cls(*values)

    def send(self, body):
        fields={"To":self.destination,"Body":body}
        fields["MessagingServiceSid" if self.service else "From"] = self.service or self.sender
        auth=base64.b64encode((self.sid+":"+self.token).encode()).decode()
        request=Request("https://api.twilio.com/2010-04-01/Accounts/"+self.sid+"/Messages.json",
                        urlencode(fields).encode(),headers={"Authorization":"Basic "+auth,
                        "Content-Type":"application/x-www-form-urlencoded"})
        with urlopen(request,timeout=6) as response:
            result=json.loads(response.read(65536))
        if not isinstance(result,dict) or not re.fullmatch(r"SM[0-9a-fA-F]{32}",str(result.get("sid",""))):
            raise ValueError("SMS acknowledgement unavailable")
        status=result.get("status")
        if status in ("failed","undelivered","canceled"):
            return "failed"
        if status=="delivered":
            return "delivered"
        return "accepted" if status in ("accepted","scheduled","queued","sending","sent") else "unconfirmed"
