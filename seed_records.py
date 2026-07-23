import uuid
import random
from datetime import datetime, timedelta, timezone
from app import app, db
from models import Patient, Laboratory, MedicalRecord


# Definitions of medical record categories and realistic templates
RECORD_TEMPLATES = {
    'Prescription': [
        ("Diabetes Follow-Up Prescription", "Patient advised Metformin 500mg daily. Monitor fasting glucose."),
        ("Hypertension Medication Rx", "Rx: Amlodipine 5mg OD. Recheck BP after 2 weeks."),
        ("Acute Asthma Management Plan", "Inhaler Budecort 200mcg twice daily as prescribed. Follow-up in 1 month."),
        ("Post-Op Pain Relief Rx", "Rx: Paracetamol 650mg TDS PRN for pain. Rest advised for 5 days."),
        ("General Health Tonic & Vitamins", "Multivitamin capsules QD, Vitamin D3 weekly booster. Drink plenty of water."),
        ("Antibiotic Course Prescription", "Amoxicillin 500mg TDS for 5 days. Complete the full course."),
        ("Allergy Relief Antihistamine", "Rx: Levocetirizine 5mg HS for seasonal allergies. Avoid triggers.")
    ],
    'Blood Test': [
        ("Complete Blood Count Report", "Hemoglobin: 14.2 g/dL. WBC: 6500 /cumm. Platelets: 2.1L /cumm. Parameters within normal range."),
        ("Lipid Profile Test", "Total Cholesterol: 210 mg/dL (Borderline High). Triglycerides: 160 mg/dL. HDL: 45 mg/dL."),
        ("Thyroid Profile (T3, T4, TSH)", "TSH: 2.4 uIU/mL. Free T4: 1.2 ng/dL. Normal thyroid function observed."),
        ("HbA1c & Fasting Glucose Report", "Fasting Blood Sugar: 108 mg/dL. HbA1c: 6.8% (Indicates pre-diabetes/diabetes control level)."),
        ("Liver Function Test (LFT)", "SGOT: 24 U/L, SGPT: 28 U/L. Bilirubin: 0.8 mg/dL. Liver enzymes are within normal limits."),
        ("Kidney Function Test (KFT)", "Urea: 22 mg/dL. Serum Creatinine: 0.9 mg/dL. Normal renal clearance."),
        ("Vitamin B12 & D3 Levels", "Vitamin D3: 18 ng/mL (Deficient). Vitamin B12: 240 pg/mL (Borderline). Supplements recommended.")
    ],
    'X-Ray': [
        ("Chest X-Ray Report", "Bilateral lung fields are clear. No active parenchymal lesions, pleural effusion, or cardiomegaly seen."),
        ("X-Ray Right Knee Joint AP/Lat", "Mild osteophytic changes noted. Reduced joint space in medial compartment indicating early osteoarthritis."),
        ("Lumbar Spine X-Ray", "No sign of vertebral collapse or listhesis. Normal alignment. Mild degenerative changes at L4-L5 level."),
        ("X-Ray Paranasal Sinuses", "Mild mucosal thickening in bilateral maxillary sinuses noted. Rest of the sinuses are normal."),
        ("Abdomen Erect X-Ray", "No free gas under diaphragm. No dilated bowel loops or radiopaque calculi seen.")
    ],
    'MRI': [
        ("MRI Brain Scan Report", "Brain parenchyma shows normal signal intensity. No acute infarct, hemorrhage, or space-occupying lesion seen."),
        ("MRI Lumbar Spine", "L4-L5 diffuse disc bulge causing mild bilateral neural foraminal stenosis and indentation of the thecal sac."),
        ("MRI Right Shoulder Joint", "Partial tear of the supraspinatus tendon. Mild joint effusion and subacromial bursitis seen."),
        ("MRI Knee Joint (Left)", "Grade II signal change in posterior horn of medial meniscus. Anterior cruciate ligament is intact.")
    ],
    'CT Scan': [
        ("HRCT Chest Scan", "Bilateral lung fields show normal attenuation. No ground glass opacities, fibrosis, or bronchiectasis seen."),
        ("CT Brain (NCCT)", "No intracranial space-occupying lesion or acute bleed seen. Ventricles and sulci appear normal."),
        ("CT Abdomen & Pelvis", "Liver, spleen, and pancreas appear normal in size and attenuation. Kidneys show normal excretion of contrast."),
        ("CT Paranasal Sinuses", "Bilateral maxillary and ethmoid sinusitis. Deviated nasal septum to the left side.")
    ],
    'Ultrasound': [
        ("USG Abdomen & Pelvis", "Normal liver size and echotexture. No gallstones or kidney stones detected. Urinary bladder is normal."),
        ("USG Obstetric Scan", "Single active intrauterine gestation of approx 20 weeks. Normal fetal cardiac activity and growth parameters."),
        ("USG Thyroid", "Bilateral lobes of thyroid appear normal. No solid or cystic nodules. Normal vascularity."),
        ("USG Scrotum", "Normal testicular size and echotexture. No evidence of hydrocele or varicocele on either side.")
    ],
    'Vaccination': [
        ("Vaccination Certificate - COVID-19", "Administered Covishield Dose 2. Batch No: 12A34B. No immediate side effects observed."),
        ("Hepatitis B Vaccination Record", "First dose of recombinant Hepatitis B vaccine administered intramuscularly."),
        ("Influenza Vaccine Certificate", "Annual flu shot administered. Patient advised normal protocol. Next dose due after one year."),
        ("Tetanus Toxoid Booster Record", "Tetanus booster administered intramuscularly following a minor laceration injury.")
    ],
    'Discharge Summary': [
        ("Discharge Summary - Acute Gastroenteritis", "Patient admitted with severe fever and vomiting. Treated with IV fluids, antibiotics. Discharged in stable condition."),
        ("Discharge Summary - Appendectomy", "Laparoscopic appendectomy performed. Uneventful post-operative recovery. Advised wound care and follow-up."),
        ("Discharge Summary - Pneumonia Care", "Patient treated for lobar pneumonia. Responded well to IV antibiotics and oxygen therapy. Discharged in stable condition."),
        ("Discharge Summary - Normal Delivery", "Healthy baby boy delivered. Mother and baby discharged in excellent health. Post-natal care instructions given.")
    ]
}

CATEGORIES = list(RECORD_TEMPLATES.keys())
DIAGNOSTIC_CATEGORIES = {'Blood Test', 'X-Ray', 'MRI', 'CT Scan', 'Ultrasound'}


def seed_records(num_records=2000):
    print(f"Starting seeding of {num_records} medical records...")
    
    app.app_context().__enter__()
    
    patients = Patient.query.all()
    if not patients:
        print("Error: No patients found in database. Seed patients first.")
        return
        
    laboratories = Laboratory.query.all()
    if not laboratories:
        print("Warning: No laboratories found. All records will be saved without laboratory links.")
        lab_ids = []
    else:
        lab_ids = [l.id for l in laboratories]
        
    patient_ids = [p.id for p in patients]
    now = datetime.now(timezone.utc)
    records_added = 0
    
    for i in range(num_records):
        patient_id = random.choice(patient_ids)
        category = random.choice(CATEGORIES)
        
        # Select realistic title and description
        templates = RECORD_TEMPLATES[category]
        title, description = random.choice(templates)
        
        # Link to lab if it's a diagnostic test
        laboratory_id = None
        if category in DIAGNOSTIC_CATEGORIES and lab_ids:
            if random.random() < 0.85:  # 85% chance of being uploaded by a lab
                laboratory_id = random.choice(lab_ids)
                
        # Generate random date in the last 5 years
        days_ago = random.randint(0, 5 * 365)
        seconds_ago = random.randint(0, 86400)
        upload_date = now - timedelta(days=days_ago, seconds=seconds_ago)
        
        # Generate dummy file path
        file_path = f"report_{i}_{uuid.uuid4().hex[:8]}.pdf"
        
        record = MedicalRecord(
            patient_id=patient_id,
            laboratory_id=laboratory_id,
            category=category,
            title=title,
            description=description,
            file_path=file_path,
            upload_date=upload_date
        )
        
        db.session.add(record)
        records_added += 1
        
        if records_added % 250 == 0:
            print(f"Generated {records_added} medical records...")
            
    try:
        db.session.commit()
        print(f"Successfully seeded {records_added} medical records in the MedicalRecord table!")
    except Exception as e:
        db.session.rollback()
        print(f"Error seeding medical records: {e}")


if __name__ == '__main__':
    seed_records(2000)
