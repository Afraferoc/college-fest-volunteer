from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import inch

def generate_certificate(filename, volunteer, position, activity, org, start, end):

    doc = SimpleDocTemplate(filename, pagesize=A4)
    styles = getSampleStyleSheet()
    elements = []

    elements.append(Spacer(1, 1*inch))
    elements.append(Paragraph("<b>CERTIFICATE OF APPRECIATION</b>", styles["Title"]))
    elements.append(Spacer(1, 0.5*inch))

    text = f"""
    This is to certify that <b>{volunteer}</b><br/><br/>
    has successfully participated as <b>{position}</b><br/><br/>
    in the event <b>{activity}</b><br/><br/>
    organized by <b>{org}</b><br/><br/>
    held from {start} to {end}.
    """

    elements.append(Paragraph(text, styles["Normal"]))
    elements.append(Spacer(1, 1*inch))
    elements.append(Paragraph("Organizer Signature", styles["Normal"]))

    doc.build(elements)