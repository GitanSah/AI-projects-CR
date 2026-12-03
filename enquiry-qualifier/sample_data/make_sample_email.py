"""Generates enquiry.eml (email + text attachment) for the demo."""
from email.message import EmailMessage
from pathlib import Path

BODY = """Hello,

We are moving our Helsinki team to a new office in Espoo and would like help with the IT side.
The new office is about 1200 m2 over two floors and we need reliable Wi-Fi coverage everywhere.
We also need a new network with firewall, as the old switches are end of life.

Please see the attached requirements. We would like the work to be ready by 15 March 2027.

Best regards,
Laura Virtanen
IT Manager, Nordic Logistics Oy
"""

ATTACHMENT = """Requirements - new office
- 85 employees, most on laptops, 20 desk phones
- Guest Wi-Fi separated from office network
- We currently use on-prem Windows servers; cloud is out of scope for now
"""


def main(out: Path = Path(__file__).parent / "enquiry.eml") -> Path:
    msg = EmailMessage()
    msg["From"] = "Laura Virtanen <laura.virtanen@nordiclogistics.fi>"
    msg["To"] = "sales@example-it.fi"
    msg["Subject"] = "Request for quote: IT for our new Espoo office"
    msg["Date"] = "Mon, 30 Nov 2026 09:12:00 +0200"
    msg.set_content(BODY)
    msg.add_attachment(ATTACHMENT.encode(), maintype="text", subtype="plain",
                       filename="requirements.txt")
    out.write_bytes(bytes(msg))
    return out


if __name__ == "__main__":
    print(main())
