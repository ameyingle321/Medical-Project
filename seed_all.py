import random
from app import app, db
from models import Patient, Doctor, Laboratory, User
from werkzeug.security import generate_password_hash

# Seeding configurations
NUM_DOCTORS = 50
NUM_PATIENTS = 300
NUM_LABORATORIES = 30

SPECIALIZATIONS = [
    'General Physician', 'Cardiologist', 'Neurologist', 'Orthopedic',
    'Dermatologist', 'Pediatrician', 'Gynecologist', 'ENT Specialist',
    'Pulmonologist', 'Oncologist'
]

HOSPITALS = [
    'Apollo Hospital', 'Fortis Healthcare', 'Max Super Speciality Hospital',
    'Manipal Hospital', 'Medanta - The Medicity', 'Kokilaben Dhirubhai Ambani Hospital',
    'Lilavati Hospital', 'Narayana Health', 'Aster Medcity', 'Sir Ganga Ram Hospital',
    'CMC Hospital', 'Tata Memorial Hospital', 'KIMS Hospital', 'Global Hospital'
]

LAB_NAMES_BASE = [
    'Apollo Diagnostics', 'HealthCare Labs', 'Precision Diagnostics', 
    'MedScan Labs', 'LifeCare Diagnostics', 'Metropolis Healthcare', 
    'Dr Lal PathLabs', 'SRL Diagnostics', 'Thyrocare Technologies', 'Pathkind Labs'
]

ACCREDITATION_STATUSES = ['NABL Accredited', 'CAP Accredited', 'ISO Certified', 'Non-Accredited']
ACCREDITATION_WEIGHTS = [0.50, 0.15, 0.25, 0.10]

# States, cities, and name pools for patients (from requested states)
STATE_POOLS = {
    'Maharashtra': {
        'male': ['Aarav', 'Aditya', 'Rahul', 'Amit', 'Sachin', 'Rohan', 'Vinayak', 'Swapnil', 'Vishal', 'Sagar', 'Abhishek', 'Prathamesh', 'Karan', 'Omkar', 'Ganesh'],
        'female': ['Priya', 'Sneha', 'Pooja', 'Anjali', 'Gautami', 'Sonali', 'Rutuja', 'Prachi', 'Shraddha', 'Sayali', 'Neha', 'Divya', 'Deepika', 'Kiran', 'Aishwarya'],
        'last_names': ['Patil', 'Deshmukh', 'Kulkarni', 'Joshi', 'Shinde', 'More', 'Pawar', 'Kadam', 'Tambe', 'Chavan', 'Bhosale', 'Gaikwad', 'Jadhav', 'Sawant', 'Phadnis'],
        'cities': ['Mumbai', 'Pune', 'Nagpur', 'Thane', 'Nashik', 'Aurangabad', 'Solapur', 'Kolhapur', 'Amravati', 'Nanded']
    },
    'Gujarat': {
        'male': ['Aarav', 'Dev', 'Parth', 'Harsh', 'Jay', 'Mihir', 'Chirag', 'Tushar', 'Jignesh', 'Ketan', 'Hardik', 'Bhavesh', 'Rajesh', 'Hiren', 'Manish'],
        'female': ['Dhruvi', 'Krishna', 'Janki', 'Hetal', 'Mansi', 'Riya', 'Khushi', 'Pooja', 'Bindiya', 'Nehal', 'Drashti', 'Kajal', 'Kinjal', 'Nisha', 'Urvi'],
        'last_names': ['Patel', 'Shah', 'Mehta', 'Trivedi', 'Vyas', 'Pandya', 'Joshi', 'Solanki', 'Parmar', 'Rathod', 'Desai', 'Trivedi', 'Zala', 'Shah', 'Sanghavi'],
        'cities': ['Ahmedabad', 'Surat', 'Vadodara', 'Rajkot', 'Bhavnagar', 'Jamnagar', 'Junagadh', 'Gandhinagar', 'Anand', 'Nadiad']
    },
    'Karnataka': {
        'male': ['Arjun', 'Karthik', 'Sandeep', 'Manjunath', 'Ramesh', 'Suresh', 'Chetan', 'Praveen', 'Naveen', 'Abhishek', 'Prakash', 'Vijay', 'Harish', 'Anil', 'Raghu'],
        'female': ['Divya', 'Kavya', 'Anusha', 'Sowmya', 'Shruti', 'Deepa', 'Rekha', 'Sneha', 'Pooja', 'Preethi', 'Nandini', 'Tejaswini', 'Roopa', 'Saritha', 'Meghana'],
        'last_names': ['Gowda', 'Hegde', 'Bhat', 'Rao', 'Kulkarni', 'Nayak', 'Shetty', 'Prasad', 'Patil', 'Joshi', 'Acharya', 'Murthy', 'Karanth', 'Kambli'],
        'cities': ['Bengaluru', 'Mysuru', 'Hubballi', 'Mangaluru', 'Belagavi', 'Davanagere', 'Ballari', 'Tumakuru', 'Shivamogga', 'Udupi']
    },
    'Tamil Nadu': {
        'male': ['Vijay', 'Rakesh', 'Anand', 'Karthik', 'Vignesh', 'Suresh', 'Ramesh', 'Balaji', 'Arun', 'Prakash', 'Senthil', 'Selvam', 'Manikandan', 'Hariharan', 'Murugan'],
        'female': ['Lakshmi', 'Priya', 'Abirami', 'Divya', 'Shalini', 'Meena', 'Sandhya', 'Deepa', 'Ramya', 'Preethi', 'Kavitha', 'Nithya', 'Saranya', 'Aishwarya', 'Anitha'],
        'last_names': ['Subramanian', 'Iyer', 'Iyengar', 'Pillai', 'Srinivasan', 'Raman', 'Krishnan', 'Raghavan', 'Natarajan', 'Mani', 'Sundaram', 'Kumar', 'Raja', 'Ganesan'],
        'cities': ['Chennai', 'Coimbatore', 'Madurai', 'Tiruchirappalli', 'Salem', 'Tirunelveli', 'Tiruppur', 'Vellore', 'Erode', 'Thanjavur']
    },
    'Kerala': {
        'male': ['Rahul', 'Abhilash', 'Arjun', 'Manoj', 'Sreejith', 'Vineeth', 'Vishnu', 'Hari', 'Deepu', 'Jibin', 'Pranav', 'Nikhil', 'Akhil', 'Saran', 'Bipin'],
        'female': ['Anjali', 'Aswathy', 'Dhanya', 'Resmi', 'Neethu', 'Sruthi', 'Arya', 'Divya', 'Gopika', 'Sneha', 'Veena', 'Maya', 'Kavya', 'Remya', 'Akhila'],
        'last_names': ['Nair', 'Pillai', 'Menon', 'Kurup', 'Nambiar', 'Panicker', 'George', 'Joseph', 'Varghese', 'Thomas', 'Kurian', 'Mathew', 'Cherian', 'Warrier'],
        'cities': ['Kochi', 'Thiruvananthapuram', 'Kozhikode', 'Thrissur', 'Kollam', 'Alappuzha', 'Palakkad', 'Kannur', 'Kottayam', 'Manjeri']
    },
    'Punjab': {
        'male': ['Gurpreet', 'Harpreet', 'Jagjit', 'Manpreet', 'Rajinder', 'Sukhwinder', 'Jaswinder', 'Dalip', 'Baldev', 'Amrit', 'Kanwar', 'Navjot', 'Angad', 'Diljit', 'Ishwar'],
        'female': ['Harjit', 'Jaspreet', 'Manpreet', 'Gurjit', 'Sukhpreet', 'Amanpreet', 'Balwinder', 'Kirandeep', 'Ravneet', 'Simran', 'Harleen', 'Prabhjot', 'Avneet', 'Komal', 'Jasleen'],
        'last_names': ['Singh', 'Kaur', 'Gill', 'Dhillon', 'Sandhu', 'Grewal', 'Sidhu', 'Bajwa', 'Cheema', 'Brar', 'Sodhi', 'Bhatia', 'Johal', 'Mann'],
        'cities': ['Amritsar', 'Ludhiana', 'Jalandhar', 'Patiala', 'Bathinda', 'Mohali', 'Pathankot', 'Hoshiarpur', 'Moga', 'Phagwara']
    },
    'Rajasthan': {
        'male': ['Vikram', 'Mahendra', 'Gajendra', 'Rajendra', 'Ramesh', 'Suresh', 'Dilip', 'Narendra', 'Sunil', 'Anil', 'Devendra', 'Rajesh', 'Sanjay', 'Mukesh', 'Harish'],
        'female': ['Sunita', 'Anita', 'Rekha', 'Mamta', 'Pinky', 'Seema', 'Priyanka', 'Pooja', 'Jyoti', 'Aarti', 'Kiran', 'Suman', 'Chandra', 'Payal', 'Babita'],
        'last_names': ['Rathore', 'Shekhawat', 'Sharma', 'Gupta', 'Choudhary', 'Jadaun', 'Meena', 'Vyas', 'Joshi', 'Bhati', 'Chawla', 'Agarwal', 'Maheshwari', 'Jangid'],
        'cities': ['Jaipur', 'Jodhpur', 'Udaipur', 'Kota', 'Bikaner', 'Ajmer', 'Bhilwara', 'Alwar', 'Sikar', 'Sri Ganganagar']
    },
    'Delhi': {
        'male': ['Aarav', 'Kabir', 'Aryan', 'Vivaan', 'Vihaan', 'Krishna', 'Ishaan', 'Reyansh', 'Atharv', 'Arjun', 'Rohan', 'Dhruv', 'Siddharth', 'Aditya', 'Rishabh'],
        'female': ['Diya', 'Saanvi', 'Anya', 'Aadhya', 'Aaradhya', 'Ananya', 'Pari', 'Myra', 'Ira', 'Sara', 'Riya', 'Kriti', 'Tanya', 'Sneha', 'Kavya'],
        'last_names': ['Sharma', 'Gupta', 'Verma', 'Kapoor', 'Khanna', 'Malhotra', 'Saxena', 'Bansal', 'Goel', 'Jain', 'Mehta', 'Chawla', 'Arora', 'Chopra'],
        'cities': ['New Delhi', 'Dwarka', 'Rohini', 'Vasant Kunj', 'Saket', 'Karol Bagh', 'Connaught Place', 'Janakpuri', 'Lajpat Nagar', 'Mayur Vihar']
    },
    'Uttar Pradesh': {
        'male': ['Abhay', 'Akhilesh', 'Rajesh', 'Shivam', 'Alok', 'Ashutosh', 'Vikas', 'Manish', 'Satish', 'Harish', 'Sanjay', 'Rahul', 'Prashant', 'Deepak', 'Sandeep'],
        'female': ['Aarti', 'Anjali', 'Poonam', 'Archana', 'Shikha', 'Ruchi', 'Sadhana', 'Ranjana', 'Pratibha', 'Shweta', 'Preeti', 'Priyanka', 'Kavita', 'Sonia', 'Kiran'],
        'last_names': ['Yadav', 'Mishra', 'Pandey', 'Shukla', 'Tiwari', 'Srivastava', 'Singh', 'Gupta', 'Sharma', 'Verma', 'Dubey', 'Tripathi', 'Dwivedi', 'Maurya'],
        'cities': ['Lucknow', 'Kanpur', 'Ghaziabad', 'Agra', 'Varanasi', 'Meerut', 'Prayagraj', 'Noida', 'Bareilly', 'Aligarh']
    },
    'West Bengal': {
        'male': ['Sourav', 'Rahul', 'Debasish', 'Amit', 'Subir', 'Joy', 'Abhijit', 'Prosenjit', 'Anirban', 'Indranil', 'Sudipto', 'Aritra', 'Bikram', 'Sayantan', 'Rohan'],
        'female': ['Priya', 'Sneha', 'Payel', 'Riya', 'Rimi', 'Tanusree', 'Debasree', 'Monalisa', 'Sanchita', 'Koyel', 'Susmita', 'Anindita', 'Debolina', 'Priyanka', 'Ishita'],
        'last_names': ['Banerjee', 'Chatterjee', 'Mukherjee', 'Sen', 'Bose', 'Das', 'Ghosh', 'Roy', 'Dutta', 'Chakraborty', 'Ganguly', 'Bhattacharya', 'Sarkar', 'Mitra'],
        'cities': ['Kolkata', 'Howrah', 'Durgapur', 'Asansol', 'Siliguri', 'Kharagpur', 'Bardhaman', 'Malda', 'Baharampur', 'Habra']
    }
}

BLOOD_GROUPS = ['O+', 'B+', 'A+', 'AB+', 'O-', 'B-', 'A-', 'AB-']
BLOOD_GROUP_WEIGHTS = [0.35, 0.25, 0.22, 0.08, 0.05, 0.02, 0.02, 0.01]

CHRONIC_CONDITIONS = ['None', 'Hypertension', 'Diabetes', 'Asthma', 'Heart Disease']
CHRONIC_WEIGHTS = [0.65, 0.15, 0.12, 0.05, 0.03]

COMMON_ALLERGIES = ['Peanuts', 'Penicillin', 'Dust Mites', 'Pollen', 'Lactose', 'Sulfonamides', 'Shellfish']


def generate_phone_number():
    return f"{random.choice([6, 7, 8, 9])}{random.randint(100000000, 999999999)}"


def seed_database():
    app.app_context().__enter__()
    
    print("Reinitializing database tables to clean up schema...")
    db.drop_all()
    db.create_all()
    print("Database tables reinitialized.")
    
    # Pre-hash password
    hashed_password = generate_password_hash('password123')
    
    existing_emails = set()
    states = list(STATE_POOLS.keys())
    
    # 1. Seed Doctors
    print(f"Generating {NUM_DOCTORS} synthetic doctors...")
    seeded_doctors = []
    
    for i in range(NUM_DOCTORS):
        state = random.choice(states)
        pool = STATE_POOLS[state]
        
        gender = random.choice(['Male', 'Female'])
        if gender == 'Male':
            first_name = random.choice(pool['male'])
        else:
            first_name = random.choice(pool['female'])
            
        last_name = random.choice(pool['last_names'])
        full_name = f"Dr. {first_name} {last_name}"
        
        email = f"dr.{first_name.lower()}.{last_name.lower()}.{random.randint(100, 99999)}@hospital.com"
        while email in existing_emails:
            email = f"dr.{first_name.lower()}.{last_name.lower()}.{random.randint(100, 99999)}@hospital.com"
        existing_emails.add(email)
        
        specialization = random.choice(SPECIALIZATIONS)
        hospital_name = random.choice(HOSPITALS)
        city = random.choice(pool['cities'])
        experience = random.randint(2, 35)
        
        doctor = Doctor(
            full_name=full_name,
            email=email,
            password=hashed_password,
            role='doctor',
            specialization=specialization,
            hospital_name=hospital_name,
            city=city,
            state=state,
            experience=experience
        )
        
        db.session.add(doctor)
        seeded_doctors.append(doctor)
        
    db.session.commit()
    print(f"Seeded {NUM_DOCTORS} doctors successfully.")
    
    # 2. Seed Patients
    print(f"Generating {NUM_PATIENTS} synthetic patients...")
    patients_added = 0
    
    # Refresh doctor instances from session
    doctor_ids = [d.id for d in seeded_doctors]
    
    for i in range(NUM_PATIENTS):
        state = random.choice(states)
        pool = STATE_POOLS[state]
        
        gender = random.choice(['Male', 'Female'])
        if gender == 'Male':
            first_name = random.choice(pool['male'])
        else:
            first_name = random.choice(pool['female'])
            
        last_name = random.choice(pool['last_names'])
        full_name = f"{first_name} {last_name}"
        
        email = f"{first_name.lower()}.{last_name.lower()}.{random.randint(100, 99999)}@gmail.com"
        while email in existing_emails:
            email = f"{first_name.lower()}.{last_name.lower()}.{random.randint(100, 99999)}@gmail.com"
        existing_emails.add(email)
        
        age = random.randint(1, 90)
        blood_group = random.choices(BLOOD_GROUPS, weights=BLOOD_GROUP_WEIGHTS, k=1)[0]
        city = random.choice(pool['cities'])
        mobile_number = generate_phone_number()
        emergency_contact = generate_phone_number()
        
        if random.random() < 0.85:
            allergies = 'None'
        else:
            allergies = random.choice(COMMON_ALLERGIES)
            
        chronic_condition = random.choices(CHRONIC_CONDITIONS, weights=CHRONIC_WEIGHTS, k=1)[0]
        
        # Link to a random doctor (One Doctor manages many Patients)
        managing_doctor_id = random.choice(doctor_ids)
        
        patient = Patient(
            full_name=full_name,
            email=email,
            password=hashed_password,
            role='patient',
            age=age,
            gender=gender,
            blood_group=blood_group,
            mobile_number=mobile_number,
            city=city,
            state=state,
            emergency_contact=emergency_contact,
            allergies=allergies,
            chronic_condition=chronic_condition,
            doctor_id=managing_doctor_id
        )
        
        db.session.add(patient)
        patients_added += 1
        
    db.session.commit()
    print(f"Seeded {patients_added} patients successfully and linked them to managing doctors!")

    # 3. Seed Laboratories
    print(f"Generating {NUM_LABORATORIES} synthetic laboratories...")
    for i in range(NUM_LABORATORIES):
        state = random.choice(states)
        pool = STATE_POOLS[state]
        city = random.choice(pool['cities'])
        
        lab_base = random.choice(LAB_NAMES_BASE)
        full_name = f"{lab_base} - {city}"
        
        # Ensure unique email
        lab_slug = lab_base.lower().replace(' ', '')
        email = f"info.{lab_slug}.{city.lower().replace(' ', '')}.{random.randint(100, 9999)}@lab.com"
        while email in existing_emails:
            email = f"info.{lab_slug}.{city.lower().replace(' ', '')}.{random.randint(100, 9999)}@lab.com"
        existing_emails.add(email)
        
        location = f"{city}, {state}"
        accreditation_status = random.choices(ACCREDITATION_STATUSES, weights=ACCREDITATION_WEIGHTS, k=1)[0]
        
        laboratory = Laboratory(
            full_name=full_name,
            email=email,
            password=hashed_password,
            role='laboratory',
            location=location,
            city=city,
            state=state,
            accreditation_status=accreditation_status
        )
        
        db.session.add(laboratory)
        
    db.session.commit()
    print(f"Seeded {NUM_LABORATORIES} laboratories successfully.")


if __name__ == '__main__':
    seed_database()
