import random
from datetime import datetime, timedelta, timezone
from app import app, db
from models import Patient, Doctor, DoctorNote

# Realistic templates for doctor consultations
CONSULTATION_TEMPLATES = [
    (
        "Type 2 Diabetes Mellitus",
        "Regular blood sugar monitoring (fasting and post-prandial), daily brisk walking for 30 mins, carbohydrate-controlled diet, follow-up in 1 month.",
        "Tab Metformin 500mg daily after breakfast. Tab Glimepiride 1mg OD before breakfast."
    ),
    (
        "Essential Hypertension",
        "Salt-restricted diet, daily cardiovascular exercise, monitor blood pressure twice weekly, stress management.",
        "Tab Amlodipine 5mg OD in the morning. Tab Telmisartan 40mg OD at bedtime."
    ),
    (
        "Acute Bronchial Asthma Exacerbation",
        "Avoid cold items, allergen avoidance, steam inhalation twice daily, follow-up if symptoms persist.",
        "Budecort 200mcg Inhaler 2 puffs BD. Foracort Inhaler 1 puff PRN for breathlessness."
    ),
    (
        "Gastroesophageal Reflux Disease (GERD)",
        "Avoid spicy/fatty foods, walk for 15 minutes after meals, do not lie down immediately after dinner, elevate head of bed.",
        "Cap Pantoprazole 40mg OD before breakfast for 14 days. Syr Mucaine Gel 2 tsp TDS after meals."
    ),
    (
        "Migraine Headaches",
        "Avoid migraine triggers (bright lights, strong odors, aged cheese), maintain regular sleep cycle, stay hydrated.",
        "Tab Naproxen 500mg PRN for acute headache. Tab Flunarizine 5mg HS as prophylaxis."
    ),
    (
        "Urinary Tract Infection (UTI)",
        "Increase oral fluid intake (at least 3 liters/day), maintain perineal hygiene, repeat urine culture after course.",
        "Tab Nitrofurantoin 100mg BD for 5 days. Tab Phenazopyridine 200mg TDS for 2 days."
    ),
    (
        "Acute Viral Gastroenteritis",
        "Bland diet (BRAT diet), ORS hydration, avoid dairy products and oily food, strict hand hygiene.",
        "ORS sachet in 1L water consumed throughout the day. Tab Loperamide 2mg BD PRN for diarrhea."
    ),
    (
        "Allergic Rhinitis",
        "Dust and pollen exposure control, saline nasal wash daily, avoid sudden temperature changes.",
        "Tab Montelukast 10mg + Levocetirizine 5mg HS. Fluticasone Nasal Spray 1 spray BD."
    ),
    (
        "Osteoarthritis of Knee Joints",
        "Low-impact physical therapy, weight reduction, quadriceps strengthening exercises, avoid squatting.",
        "Tab Aceclofenac 100mg + Paracetamol 325mg BD PRN. Tab Glucosamine + Chondroitin OD."
    ),
    (
        "Vitamin D3 Deficiency",
        "Sun exposure daily, dietary calcium enhancement, repeat levels after 3 months.",
        "Sachet Cholecalciferol (Vitamin D3) 60K weekly for 8 weeks with milk."
    ),
    (
        "Iron Deficiency Anemia",
        "Iron-rich diet (green leafy vegetables, beetroot, pomegranate), avoid tea/coffee near meal times.",
        "Tab Ferrous Ascorbate + Folic Acid OD after lunch for 3 months. Vitamin C 500mg OD."
    ),
    (
        "Generalized Anxiety Disorder",
        "Cognitive behavioral therapy, regular meditation, deep breathing exercises, limit caffeine intake.",
        "Tab Escitalopram 10mg OD. Tab Clonazepam 0.25mg PRN for panic episodes."
    )
]


def seed_notes(num_records=1000):
    print(f"Starting seeding of {num_records} doctor consultation notes...")
    
    app.app_context().__enter__()
    
    patients = Patient.query.all()
    if not patients:
        print("Error: No patients found. Seed patients first.")
        return
        
    doctors = Doctor.query.all()
    if not doctors:
        print("Error: No doctors found. Seed doctors first.")
        return
        
    doctor_ids = [d.id for d in doctors]
    now = datetime.now(timezone.utc)
    notes_added = 0
    
    for i in range(num_records):
        patient = random.choice(patients)
        
        # Consult managing doctor with 70% probability, otherwise consult a random doctor
        if patient.doctor_id and random.random() < 0.70:
            doctor_id = patient.doctor_id
        else:
            doctor_id = random.choice(doctor_ids)
            
        # Select realistic diagnosis template
        diagnosis, treatment, prescription = random.choice(CONSULTATION_TEMPLATES)
        
        # Generate random date in the last 5 years
        days_ago = random.randint(0, 5 * 365)
        seconds_ago = random.randint(0, 86400)
        visit_date = now - timedelta(days=days_ago, seconds=seconds_ago)
        
        note = DoctorNote(
            patient_id=patient.id,
            doctor_id=doctor_id,
            diagnosis=diagnosis,
            treatment=treatment,
            prescription=prescription,
            created_at=visit_date
        )
        
        db.session.add(note)
        notes_added += 1
        
        if notes_added % 200 == 0:
            print(f"Generated {notes_added} doctor notes...")
            
    try:
        db.session.commit()
        print(f"Successfully seeded {notes_added} consultation notes in DoctorNote table!")
    except Exception as e:
        db.session.rollback()
        print(f"Error seeding doctor notes: {e}")


if __name__ == '__main__':
    seed_notes(1000)
