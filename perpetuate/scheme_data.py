"""
Canonical NIT Srinagar B.Tech Scheme (Batch-2023 Onwards) curriculum dataset for PERPETUATE.

Includes:
- First-Year Group A (CIV, MEC, CHE, MME) and Group B (ELE, ECE, CSE, ITE) Semesters 1-2
- Semesters 3-8 core, laboratory, seminar, training, and project offerings across all 8 branches
- Department Program Electives, Honors Electives, and Institute Open Electives (kept unbound to Year/Sem)
- Extra curated elective entries (e.g. Applied Statistics) and the Miscellaneous fallback bucket
- Non-overlapping initial canonical SubjectAlias mappings
"""

from .models import normalize_course_code, normalize_title_key

YEAR1_GROUP_A_BRANCHES = ('CIV', 'MEC', 'CHE', 'MME')
YEAR1_GROUP_B_BRANCHES = ('ELE', 'ECE', 'CSE', 'ITE')
ALL_BRANCHES = YEAR1_GROUP_A_BRANCHES + YEAR1_GROUP_B_BRANCHES


def _key(code: str, title: str) -> tuple[str, str]:
    return (normalize_course_code(code), normalize_title_key(title))


def _infer_offering_role(course_kind: str, code: str, title: str, explicit_role: str | None = None) -> str:
    if explicit_role:
        return explicit_role
    if course_kind in ('ELECTIVE', 'OPEN_ELECTIVE', 'HONORS', 'AUDIT'):
        return course_kind
    code_u = normalize_course_code(code)
    title_l = title.lower()
    if (
        'laboratory' in title_l
        or title_l.endswith(' lab')
        or '- lab' in title_l
        or 'lab i' in title_l
        or 'lab ii' in title_l
        or 'workshop practice' in title_l
        or 'survey camp' in title_l
        or 'web programming' in title_l
        or 'eda tools' in title_l
        or (len(code_u) >= 3 and code_u[2] == 'L' and 'pre-project' not in title_l and 'project' not in title_l)
    ):
        return 'LAB'
    if (
        'project' in title_l
        or 'seminar' in title_l
        or 'training' in title_l
        or 'internship' in title_l
        or 'viva' in title_l
    ):
        return 'PROJECT_SEMINAR'
    return 'CORE'


# ---------------------------------------------------------------------------
# First-Year Common + Group A / Group B Rotated Courses (Pages 2-31)
# Tuple format: (code, title, credits, dept, course_kind, explicit_role)
# ---------------------------------------------------------------------------

YEAR1_SEM1_ALL = [
    ('HST101', 'Basic English and Communication Skills', 3, 'HST', 'CORE', 'CORE'),
    ('MAT101', 'Mathematics I', 3, 'MAT', 'CORE', 'CORE'),
]

YEAR1_SEM2_ALL = [
    ('HST102', 'Advanced English and Communication Skills', 3, 'HST', 'CORE', 'CORE'),
    ('MAT102', 'Mathematics II', 3, 'MAT', 'CORE', 'CORE'),
]

# Group A Sem 1 == Group B Sem 2
YEAR1_SLOT_A1_B2 = [
    ('EET101', 'Basic Electrical Engineering', 3, 'ELE', 'CORE', 'CORE'),
    ('ITT101', 'Computer Programming', 3, 'ITE', 'CORE', 'CORE'),
    ('CHT101', 'Engineering Chemistry', 3, 'CHM', 'CORE', 'CORE'),
    ('CVT102', 'Engineering Drawing', 3, 'CIV', 'CORE', 'CORE'),
    ('CHL101', 'Chemistry Laboratory', 1, 'CHM', 'CORE', 'LAB'),
    ('ITL101', 'Computer Programming Laboratory', 1, 'ITE', 'CORE', 'LAB'),
    ('NBA101', 'Fundamental Knowledge of Accreditation', 0, 'NBA', 'AUDIT', 'AUDIT'),
]

# Group B Sem 1 == Group A Sem 2
YEAR1_SLOT_B1_A2 = [
    ('MET101', 'Elements of Mechanical Engineering', 3, 'MEC', 'CORE', 'CORE'),
    ('PHT101', 'Engineering Physics', 3, 'PHY', 'CORE', 'CORE'),
    ('CHT102', 'Environmental Studies', 3, 'CHM', 'CORE', 'CORE'),
    ('CVT101', 'Engineering Mechanics', 3, 'CIV', 'CORE', 'CORE'),
    ('HSL101', 'English Language Laboratory', 1, 'HST', 'CORE', 'LAB'),
    ('PHL101', 'Engineering & Applied Physics Laboratory', 1, 'PHY', 'CORE', 'LAB'),
    ('WSL101', 'Workshop Practice', 2, 'WSH', 'CORE', 'LAB'),
]


# ---------------------------------------------------------------------------
# Semesters 3-8 Core / Lab / Project Courses per Branch
# Tuple format: (code, title, credits[, dept_override[, explicit_role]])
# ---------------------------------------------------------------------------

BRANCH_SEMESTER_COURSES = {
    'MEC': {
        3: [
            ('MET201', 'Mechanics of Materials-I', 3),
            ('MET202', 'Fundamentals of Dynamics', 3),
            ('MET203', 'Manufacturing Processes-I', 3),
            ('MET204', 'Engineering Thermodynamics', 3),
            ('MET205', 'Fluid Mechanics-I', 3),
            ('HST059', 'Society and Sensitivity', 3, 'HST'),
            ('MEL211', 'Manufacturing Processes-I Lab', 1, 'MEC', 'LAB'),
            ('MEL212', 'Fluid Mechanics Lab', 1, 'MEC', 'LAB'),
            ('MEL213', 'Machine Drawing & Solid Modeling Lab', 1, 'MEC', 'LAB'),
        ],
        4: [
            ('MET251', 'Mechanics of Materials-II', 3),
            ('MET252', 'Theory of Machines-I', 3),
            ('MET253', 'Manufacturing Processes-II', 3),
            ('MET254', 'Heat Transfer', 3),
            ('MET255', 'Applied Thermodynamics-I', 3),
            ('MAT204', 'Mathematics-III', 3, 'MAT'),
            ('MEL261', 'Mechanics of Materials Lab', 1, 'MEC', 'LAB'),
            ('MEL262', 'Theory of Machines-I Lab', 1, 'MEC', 'LAB'),
            ('MEL263', 'Manufacturing Processes-II Lab', 1, 'MEC', 'LAB'),
            ('MEL264', 'Heat Transfer Lab', 1, 'MEC', 'LAB'),
        ],
        5: [
            ('MET301', 'Machine Design-I', 3),
            ('MET302', 'Theory of Machines-II', 3),
            ('MET303', 'Material Science and Engineering', 3),
            ('MET304', 'Applied Thermodynamics-II', 3),
            ('MET305', 'Industrial Engineering-I', 3),
            ('MEL311', 'Theory of Machines-II Lab', 1, 'MEC', 'LAB'),
            ('MEL312', 'Thermal Engineering Lab', 1, 'MEC', 'LAB'),
            ('MEL313', 'Research Lab', 1, 'MEC', 'LAB'),
        ],
        6: [
            ('MET351', 'Machine Design-II', 3),
            ('MET352', 'Fluid Mechanics-II', 3),
            ('MET353', 'Industrial Engineering-II', 3),
            ('MAT214', 'Mathematics-IV', 3, 'MAT'),
            ('MEL361', 'Industrial Engineering Lab', 1, 'MEC', 'LAB'),
            ('MEI371', 'Industrial Training', 1, 'MEC', 'PROJECT_SEMINAR'),
            ('MES381', 'Seminar', 1, 'MEC', 'PROJECT_SEMINAR'),
        ],
        7: [
            ('MET401', 'Measurement and Instrumentation', 3),
            ('HST052', 'Engineering Economics', 3, 'HST'),
            ('MEL411', 'Simulation Lab', 1, 'MEC', 'LAB'),
            ('MEP421', 'Pre Project', 2, 'MEC', 'PROJECT_SEMINAR'),
        ],
        8: [
            ('MEP451', 'Project', 6, 'MEC', 'PROJECT_SEMINAR'),
        ],
    },
    'CHE': {
        3: [
            ('CET201', 'Chemical Process Calculations', 3),
            ('CET202', 'Process Fluid Mechanics', 3),
            ('CET203', 'Mechanical Operations', 3),
            ('CET204', 'Process Instrumentation', 3),
            ('CET205', 'Chemical Engineering Thermodynamics-I', 3),
            ('HST201', 'Engineering Ethics', 3, 'HST'),
            ('MAT201', 'Numerical Methods', 3, 'MAT'),
            ('CEL201', 'Mechanical Operations Laboratory', 1, 'CHE', 'LAB'),
        ],
        4: [
            ('CET250', 'Chemical Reaction Engineering-I', 3),
            ('CET251', 'Chemical Engineering Thermodynamics-II', 3),
            ('CET252', 'Heat Transfer', 3),
            ('CET253', 'Chemical Process Technology', 3),
            ('MAT250', 'Chemical Engineering Mathematics', 3, 'MAT'),
            ('HST250', 'Engineering Economics and Management', 3, 'HST'),
            ('CEL250', 'Energy Technology Laboratory', 1, 'CHE', 'LAB'),
            ('CEL251', 'Fluid Mechanics Laboratory', 1, 'CHE', 'LAB'),
        ],
        5: [
            ('CET306', 'Process Equipment Design-I', 3),
            ('CET307', 'Chemical Reaction Engineering-II', 3),
            ('CET308', 'Mass Transfer-I', 3),
            ('CET309', 'Biochemical Engineering', 3),
            ('CEL302', 'Heat Transfer Laboratory', 1, 'CHE', 'LAB'),
            ('CEL303', 'Computer Simulation Laboratory', 1, 'CHE', 'LAB'),
        ],
        6: [
            ('CET354', 'Process Equipment Design-II', 3),
            ('CET355', 'Chemical Process Safety', 3),
            ('CET356', 'Process Dynamics and Control', 3),
            ('CET357', 'Mass Transfer-II', 3),
            ('CEL352', 'Chemical Reaction Engineering Laboratory', 1, 'CHE', 'LAB'),
            ('CEL353', 'Mass Transfer Laboratory', 1, 'CHE', 'LAB'),
            ('CEI350', 'Industrial/Research Training and Presentation', 1, 'CHE', 'PROJECT_SEMINAR'),
            ('CES350', 'Seminar', 1, 'CHE', 'PROJECT_SEMINAR'),
        ],
        7: [
            ('CEP401', 'Pre-project work', 2, 'CHE', 'PROJECT_SEMINAR'),
            ('CET410', 'Transport Phenomena', 3),
            ('CET411', 'Process Economics and Plant Design', 3),
            ('CEL404', 'Process Dynamics and Control Laboratory', 1, 'CHE', 'LAB'),
            ('CEL405', 'Biochemical Engineering Laboratory', 1, 'CHE', 'LAB'),
        ],
        8: [
            ('CEP450', 'Project Work', 6, 'CHE', 'PROJECT_SEMINAR'),
        ],
    },
    'ECE': {
        3: [
            ('ECT201', 'Electronics-I', 3),
            ('ECT202', 'Network Analysis', 3),
            ('ECT203', 'Signals and Systems', 3),
            ('ECT208', 'Electronic Engineering Materials', 3),
            ('HST009', 'Philosophy for Engineers: Society, Culture and Ethics', 3, 'HST'),
            ('MAT203', 'Mathematics III', 3, 'MAT'),
            ('ECL204', 'Electronics-I Lab', 1, 'ECE', 'LAB'),
            ('ECL205', 'Circuit Analysis Lab', 1, 'ECE', 'LAB'),
            ('ECL209', 'Signals & Systems Lab', 1, 'ECE', 'LAB'),
        ],
        4: [
            ('ECT250', 'Electronics-II', 3),
            ('ECT251', 'Digital Electronics & Logic Design', 3),
            ('ECT252', 'Communication-I', 3),
            ('ECT253', 'Applied EMF & Waves', 3),
            ('ECT259', 'Control Systems', 3),
            ('MAT213', 'Mathematics IV', 3, 'MAT'),
            ('ECL254', 'Electronics-II Lab', 1, 'ECE', 'LAB'),
            ('ECL255', 'Digital Electronics & Logic Design Lab', 1, 'ECE', 'LAB'),
            ('ECL256', 'Communication-I Lab', 1, 'ECE', 'LAB'),
        ],
        5: [
            ('ECT301', 'Microprocessor', 3),
            ('ECT302', 'Electronic Devices', 3),
            ('ECT303', 'Communication-II', 3),
            ('ECT304', 'Antenna and Wave Propagation', 3),
            ('MAT301', 'Mathematics-V', 3, 'MAT'),
            ('ECL305', 'Microprocessor Lab', 1, 'ECE', 'LAB'),
            ('ECL306', 'Communication-II Lab', 1, 'ECE', 'LAB'),
        ],
        6: [
            ('ECT350', 'Digital Signal Processing', 3),
            ('ECT351', 'VLSI Design', 3),
            ('ECT352', 'Computer Organization & Architecture', 3),
            ('ECT353', 'Data Communication', 3),
            ('ECS355', 'Seminar', 1, 'ECE', 'PROJECT_SEMINAR'),
            ('ECL356', 'VLSI Design Lab', 1, 'ECE', 'LAB'),
            ('ECL357', 'Digital Signal Processing Lab', 1, 'ECE', 'LAB'),
            ('ECI358', 'Industrial Training', 1, 'ECE', 'PROJECT_SEMINAR'),
        ],
        7: [
            ('ECT401', 'Microwave Engineering', 3),
            ('ECT402', 'Wireless Communication', 3),
            ('ECT403', 'Electronic Measurement & Instrumentation', 3),
            ('HST010', 'Industrial Organization & Management', 3, 'HST'),
            ('ECP404', 'Project pre-work', 2, 'ECE', 'PROJECT_SEMINAR'),
            ('ECL405', 'Microwave Engineering Lab', 1, 'ECE', 'LAB'),
            ('ECL407', 'EDA Tools I', 1, 'ECE', 'LAB'),
        ],
        8: [
            ('ECP450', 'Project Major', 6, 'ECE', 'PROJECT_SEMINAR'),
        ],
    },
    'MME': {
        3: [
            ('MMT201', 'Electronic, Magnetic and Di-electric Materials', 3),
            ('MMT202', 'Thermodynamics of Materials', 3),
            ('MMT203', 'Physical Metallurgy', 3),
            ('MMT204', 'Mineral Dressing & Principles of Extractive Metallurgy', 3),
            ('MAT206', 'Probability and Statistics', 3, 'MAT'),
            ('HST006', 'Entrepreneurship Development', 3, 'HST'),
            ('MML205', 'Laboratory Practice in Physical Metallurgy', 1, 'MME', 'LAB'),
            ('MML206', 'Laboratory Practice in Mineral Dressing & Principles of Extractive Metallurgy', 1, 'MME', 'LAB'),
        ],
        4: [
            ('MMT250', 'Phase Transformation and Heat Treatment of Metals', 3),
            ('MMT251', 'Kinetics of Metallurgical Processes', 3),
            ('MMT252', 'Non-Ferrous Metal Extraction', 3),
            ('MMT253', 'Joining of Materials', 3),
            ('MAT216', 'Numerical Methods', 3, 'MAT'),
            ('HST004', 'Engineering Economics and Management', 3, 'HST'),
            ('MML254', 'Laboratory Practice in Heat Treatment', 1, 'MME', 'LAB'),
            ('MML255', 'Laboratory Practice in Joining of Materials', 1, 'MME', 'LAB'),
        ],
        5: [
            ('MMT301', 'Corrosion Engineering', 3),
            ('MMT302', 'Iron Making', 3),
            ('MMT303', 'Mechanical Behaviour of Materials', 3),
            ('MMT304', 'Materials Characterisation', 3),
            ('MML308', 'Laboratory Practice in Corrosion Engineering', 1, 'MME', 'LAB'),
            ('MML309', 'Laboratory Practice in Mechanical Behaviour of Materials', 1, 'MME', 'LAB'),
            ('MML310', 'Laboratory Practice in Materials Characterisation', 1, 'MME', 'LAB'),
        ],
        6: [
            ('MMT351', 'Ceramic Technology', 3),
            ('MMT352', 'Steel Making', 3),
            ('MMT353', 'Powder Metallurgy', 3),
            ('MMT354', 'Mechanical Working of Materials', 3),
            ('MML358', 'Laboratory Practice in Ceramic Technology', 1, 'MME', 'LAB'),
            ('MML359', 'Laboratory Practice in Mechanical Working of Materials', 1, 'MME', 'LAB'),
            ('MMI360', 'Industrial Training/Internship', 1, 'MME', 'PROJECT_SEMINAR'),
            ('MMS361', 'Seminar', 1, 'MME', 'PROJECT_SEMINAR'),
        ],
        7: [
            ('MMT401', 'Metal Casting', 3),
            ('MMT402', 'Polymer Technology', 3),
            ('MML409', 'Laboratory Practice in Metal Casting', 1, 'MME', 'LAB'),
            ('MML410', 'Laboratory Practice in Polymer Technology', 1, 'MME', 'LAB'),
            ('MMP411', 'Project Preliminary Work', 2, 'MME', 'PROJECT_SEMINAR'),
        ],
        8: [
            ('MMT451', 'Non-Destructive Testing and Evaluation', 3),
            ('MML456', 'Laboratory Practice in Non-Destructive Testing', 1, 'MME', 'LAB'),
            ('MMP457', 'Major Project', 6, 'MME', 'PROJECT_SEMINAR'),
        ],
    },
    'ELE': {
        3: [
            ('MAT202', 'Mathematics III', 3, 'MAT'),
            ('EET201', 'Electric Circuit Analysis', 3),
            ('EET202', 'Electric Machines I', 3),
            ('EET203', 'Signals & Systems', 3),
            ('ECT206', 'Electronic Devices and Circuits', 3, 'ECE'),
            ('PHT203', 'Electromagnetic Field & Waves', 3, 'PHY'),
            ('EEL201', 'Electric Circuit Analysis Lab', 1, 'ELE', 'LAB'),
            ('ECL207', 'Electronic Devices and Circuits Lab', 1, 'ECE', 'LAB'),
            ('EEL204', 'Python Programming Lab', 1, 'ELE', 'LAB'),
        ],
        4: [
            ('EET250', 'Electrical Measurements and Instrumentation', 3),
            ('EET251', 'Electric Machines II', 3),
            ('EET252', 'Power Systems I', 3),
            ('EET253', 'Control Systems I', 3),
            ('ECT251', 'Digital Electronics & Logic Design', 3, 'ECE'),
            ('HST003', 'Basic Management Principles', 3, 'HST'),
            ('EEL251', 'Electric Machines Lab I', 1, 'ELE', 'LAB'),
            ('EEL253', 'Control Systems LAB', 1, 'ELE', 'LAB'),
            ('EEL250', 'Electrical Measurements and Instrumentation Lab', 1, 'ELE', 'LAB'),
        ],
        5: [
            ('MAT303', 'Mathematics IV', 3, 'MAT'),
            ('EET301', 'Control Systems II', 3),
            ('EET302', 'Power Systems II', 3),
            ('EET303', 'Power Electronics', 3),
            ('EET304', 'Electric Machines III', 3),
            ('EEL302', 'Power Systems Lab I', 1, 'ELE', 'LAB'),
            ('EEL303', 'Power Electronics Lab', 1, 'ELE', 'LAB'),
            ('EEL305', 'Electric Machines Lab II', 1, 'ELE', 'LAB'),
        ],
        6: [
            ('EET350', 'Power Systems III', 3),
            ('EET351', 'Electric Drives', 3),
            ('EET352', 'Design of Electric Machines', 3),
            ('EET353', 'Microprocessors', 3),
            ('EEL350', 'Power Systems Lab II', 1, 'ELE', 'LAB'),
            ('EEL353', 'Microprocessors Lab', 1, 'ELE', 'LAB'),
            ('EES355', 'Seminar', 1, 'ELE', 'PROJECT_SEMINAR'),
            ('EEL356', 'Industrial Training & Viva', 1, 'ELE', 'PROJECT_SEMINAR'),
        ],
        7: [
            ('EET401', 'Power System Protection', 3),
            ('HST009', 'Personal Financial Planning', 3, 'HST'),
            ('EEL401', 'Power System Protection Lab', 1, 'ELE', 'LAB'),
            ('EEP402', 'Pre-Project', 2, 'ELE', 'PROJECT_SEMINAR'),
        ],
        8: [
            ('EEP450', 'Project', 6, 'ELE', 'PROJECT_SEMINAR'),
        ],
    },
    'CSE': {
        3: [
            ('CST201', 'Object Oriented Programming', 3),
            ('CSL202', 'Object Oriented Programming - Lab', 1, 'CSE', 'LAB'),
            ('CST203', 'Database Management Systems', 3),
            ('CSL204', 'Database Management Systems - Lab', 1, 'CSE', 'LAB'),
            ('CST205', 'Software Engineering', 3),
            ('ECT205', 'Electronic Devices and Circuits', 3, 'ECE'),
            ('ECL206', 'Electronic Devices and Circuits Lab', 1, 'ECE', 'LAB'),
            ('MAT207', 'Discrete Mathematics', 3, 'MAT'),
            ('HST006', 'Entrepreneurship Development', 3, 'HST'),
        ],
        4: [
            ('CST250', 'Data Structures', 3),
            ('CSL251', 'Data Structures - Lab', 1, 'CSE', 'LAB'),
            ('CST252', 'Internet & Web Technologies', 3),
            ('CST253', 'Theory of Computation', 3),
            ('ECT251', 'Digital Electronics & Logic Design', 3, 'ECE'),
            ('ECL255', 'Digital Electronics & Logic Design Lab', 1, 'ECE', 'LAB'),
            ('MAT217', 'Probability & Statistics', 3, 'MAT'),
            ('HST058', 'Project Management', 3, 'HST'),
        ],
        5: [
            ('CST306', 'Design & Analysis of Algorithms', 3),
            ('CST307', 'Microprocessor', 3),
            ('CSL308', 'Microprocessor - Lab', 1, 'CSE', 'LAB'),
            ('CST309', 'Operating Systems', 3),
            ('CST310', 'Python Programming', 3),
            ('CSL311', 'Python Programming - Lab', 1, 'CSE', 'LAB'),
            ('ECT307', 'Communication Systems', 3, 'ECE'),
            ('ECL308', 'Communication Systems Lab', 1, 'ECE', 'LAB'),
        ],
        6: [
            ('CST354', 'Artificial Intelligence', 3),
            ('CSL355', 'Artificial Intelligence - Lab', 1, 'CSE', 'LAB'),
            ('CST356', 'Computer Networks', 3),
            ('CSL357', 'Computer Networks - Lab', 1, 'CSE', 'LAB'),
            ('CST358', 'Computer Organization & Architecture', 3),
            ('CST359', 'Java Programming', 3),
            ('CSL360', 'Java Programming Lab', 1, 'CSE', 'LAB'),
            ('CSI361', 'Industrial Training or Internship', 1, 'CSE', 'PROJECT_SEMINAR'),
        ],
        7: [
            ('CST412', 'Network Security', 3),
            ('CSL413', 'Network Security - Lab', 1, 'CSE', 'LAB'),
            ('CST414', 'Compiler Design', 3),
            ('CSP415', 'Pre-Project', 2, 'CSE', 'PROJECT_SEMINAR'),
            ('CSS416', 'Seminar', 1, 'CSE', 'PROJECT_SEMINAR'),
        ],
        8: [
            ('CSP462', 'Project', 6, 'CSE', 'PROJECT_SEMINAR'),
        ],
    },
    'ITE': {
        3: [
            ('ITT201', 'Data Structures', 3),
            ('EET254', 'Control System', 3, 'ELE'),
            ('ITT202', 'Logic and Graphic Theory', 3),
            ('ITT203', 'Object Oriented Programming', 3),
            ('ECT206', 'Electronic Devices and Circuits', 3, 'ECE'),
            ('MAT208', 'Discrete Mathematics', 3, 'MAT'),
            ('ITL201', 'Data Structures Lab', 1, 'ITE', 'LAB'),
            ('ITL203', 'Object-Oriented Programming Lab', 1, 'ITE', 'LAB'),
            ('ECL207', 'Electronic Devices and Circuits Lab', 1, 'ECE', 'LAB'),
            ('ITL204', 'Web Programming', 2, 'ITE', 'LAB'),
        ],
        4: [
            ('ITT251', 'Operating Systems', 3),
            ('ITT252', 'Software Engineering', 3),
            ('ECT251', 'Digital Electronics & Logic Design', 3, 'ECE'),
            ('ITT253', 'Database Management System', 3),
            ('MAT218', 'Introduction to Probability and Statistics', 3, 'MAT'),
            ('ECT257', 'Signal and Systems', 3, 'ECE'),
            ('ECL255', 'Digital Electronics & Logic Design Lab', 1, 'ECE', 'LAB'),
            ('ITL251', 'Operating System Lab', 1, 'ITE', 'LAB'),
            ('ITL253', 'Database Management System Lab', 1, 'ITE', 'LAB'),
        ],
        5: [
            ('ITT301', 'Design and Analysis of Algorithms', 3),
            ('ITT302', 'Artificial Intelligence', 3),
            ('ITT303', 'Computer Organization & Architecture', 3),
            ('ITT304', 'Theory of Computation', 3),
            ('ITL301', 'Design & Analysis of Algorithms Lab', 1, 'ITE', 'LAB'),
            ('ITL302', 'Artificial Intelligence Lab', 1, 'ITE', 'LAB'),
        ],
        6: [
            ('ITT351', 'Computer Networks', 3),
            ('ITT352', 'Machine Learning', 3),
            ('ITT353', 'Big Data', 3),
            ('ITL351', 'Computer Networks Lab', 1, 'ITE', 'LAB'),
            ('ITL352', 'Machine Learning Lab', 1, 'ITE', 'LAB'),
            ('ITL354', 'Seminar', 1, 'ITE', 'PROJECT_SEMINAR'),
            ('ITL355', 'Industrial Training and Internship', 1, 'ITE', 'PROJECT_SEMINAR'),
        ],
        7: [
            ('ITT401', 'Image Processing', 3),
            ('HST006', 'Entrepreneurship Development', 3, 'HST'),
            ('ITL401', 'Image Processing Lab', 1, 'ITE', 'LAB'),
            ('ITP402', 'Pre-Project', 2, 'ITE', 'PROJECT_SEMINAR'),
        ],
        8: [
            ('ITP451', 'Project', 6, 'ITE', 'PROJECT_SEMINAR'),
            ('HST004', 'Engineering Economics and Management', 3, 'HST'),
        ],
    },
    'CIV': {
        3: [
            ('CVT201', 'Structural Analysis-I', 3),
            ('CVL201', 'Structural Analysis Lab', 1, 'CIV', 'LAB'),
            ('CVT202', 'Fluid Mechanics', 3),
            ('CVL202', 'Fluid Mechanics Lab-I', 1, 'CIV', 'LAB'),
            ('CVT203', 'Surveying-I', 3),
            ('CVL203', 'Surveying Lab-I', 1, 'CIV', 'LAB'),
            ('MAT201', 'Mathematics-III', 3, 'MAT'),
            ('CVT204', 'Building Materials and Construction', 3),
            ('HST202', 'Basics of Industrial Economics and Management', 3, 'HST'),
        ],
        4: [
            ('CVT251', 'Structural Analysis-II', 3),
            ('CVT252', 'Fluid Flow in Pipes and Channels', 3),
            ('CVL252', 'Fluid Mechanics Lab-II', 1, 'CIV', 'LAB'),
            ('CVT253', 'Surveying-II', 3),
            ('CVL253', 'Surveying Lab-II', 1, 'CIV', 'LAB'),
            ('CVT254', 'Engineering Geology', 3),
            ('CVL254', 'Geology Lab', 1, 'CIV', 'LAB'),
            ('CVT255', 'Civil Engineering Drawing', 3),
            ('CVL255', 'Survey Camp', 2, 'CIV', 'LAB'),
            ('MAT256', 'Mathematics-IV', 3, 'MAT'),
        ],
        5: [
            ('CVT301', 'Design of Reinforced Concrete Structures-I', 3),
            ('CVL301', 'Concrete Lab', 1, 'CIV', 'LAB'),
            ('CVT302', 'Highway Engineering', 3),
            ('CVL302', 'Highway Engineering Lab', 1, 'CIV', 'LAB'),
            ('CVT303', 'Geotechnical Engineering-I', 3),
            ('CVL303', 'Geotechnical Lab-I', 1, 'CIV', 'LAB'),
            ('CVT304', 'Water Resources Engineering', 3),
            ('CVT305', 'Quantity Surveying and Cost Evaluation', 3),
            ('HST301', 'Philosophy for Engineers: Society, Culture and Ethics', 3, 'HST'),
        ],
        6: [
            ('CVT351', 'Design of Steel Structures', 3),
            ('CVT352', 'Traffic Engineering', 3),
            ('CVL352', 'Traffic Engineering Lab', 1, 'CIV', 'LAB'),
            ('CVT353', 'Geotechnical Engineering-II', 3),
            ('CVL353', 'Geotechnical Lab-II', 1, 'CIV', 'LAB'),
            ('CVT354', 'Environmental Engineering-I', 3),
            ('CVL354', 'Water Quality Lab', 1, 'CIV', 'LAB'),
            ('CVT3501', 'Industrial Training and Presentation', 1, 'CIV', 'PROJECT_SEMINAR'),
        ],
        7: [
            ('CVS4001', 'Seminar', 1, 'CIV', 'PROJECT_SEMINAR'),
            ('CVL4002', 'Pre-Project work', 2, 'CIV', 'PROJECT_SEMINAR'),
        ],
        8: [
            ('CVL4501', 'Project', 6, 'CIV', 'PROJECT_SEMINAR'),
            ('CVV4502', 'Professional Viva', 1, 'CIV', 'PROJECT_SEMINAR'),
        ],
    },
}


# ---------------------------------------------------------------------------
# Electives (Unbound to strict Year/Semester: semester=None, is_elective=True)
# Format per group: (branch, course_kind, entries)
# Entry tuple: (code, title[, credits[, dept_override]])
# ---------------------------------------------------------------------------

ELECTIVE_GROUPS = [
    ('MEC', 'OPEN_ELECTIVE', [
        ('MET901', 'Introduction to Mechatronics', 3),
        ('MET902', 'Introduction to Electric Vehicle', 3),
        ('MET903', 'Basic Robot Mechanics', 3),
        ('MET904', 'Sustainable Engineering', 3),
    ]),
    ('MEC', 'ELECTIVE', [
        ('MET4002', 'Material Testing Inspection & Characterization', 4),
        ('MET4003', 'Refrigeration & Air Conditioning', 4),
        ('MET4004', 'Basic Fracture Mechanics', 4),
        ('MET4005', 'Advanced Manufacturing Technology', 4),
    ]),
    ('CHE', 'HONORS', [
        ('MAT029', 'Applied Mathematics for Chemical Engineers', 3, 'MAT'),
        ('CET030', 'Membrane Science and Engineering', 3),
        ('CET031', 'Risk Analysis and Hazards', 3),
        ('HST032', 'Innovation Management', 3, 'HST'),
        ('CET033', 'Multi-Component Distillation', 3),
        ('CET034', 'Heterogeneous Catalysis', 3),
        ('CEL035', 'Advanced Computational Laboratory', 1),
        ('CEL036', 'Instrumentation Laboratory', 1),
    ]),
    ('CHE', 'ELECTIVE', [
        ('MAT001', 'Operation Research', 3, 'MAT'),
        ('CET002', 'Material Science and Technology', 3),
        ('CET003', 'Cement Technology', 3),
        ('CET008', 'Industrial Pollution Abatement', 3),
        ('CET009', 'Instrumental Methods of Analysis', 3),
        ('CET010', 'Clean Technology in Process Industries', 3),
        ('CET015', 'Nano-Science and Technology', 3),
        ('CET016', 'Microfluidics', 3),
        ('CET017', 'Advanced Separation Processes', 3),
        ('CET018', 'Process Heat Integration', 3),
        ('CET019', 'Polymer Science and Engineering', 3),
        ('CET020', 'Energy Technology', 3),
        ('CET022', 'Environmental Engineering', 3),
        ('CET023', 'Computational Fluid Dynamics', 3),
        ('CET024', 'Modeling and Simulation of Chemical Process Systems', 3),
        ('CET025', 'Bioresource Technology', 3),
        ('CET026', 'Fuel Cell Technology', 3),
        ('CET027', 'Petroleum Refining', 3),
    ]),
    ('CHE', 'OPEN_ELECTIVE', [
        ('CETB1901', 'Energy Technology', 3),
        ('CETB2902', 'Membrane Science and Engineering', 3),
        ('CETB1951', 'Petroleum Refining', 3),
        ('CETB2952', 'Waste Management', 3),
    ]),
    ('ECE', 'ELECTIVE', [
        ('ECT001', 'Advanced Microcontrollers', 3),
        ('ECT002', 'Analog CMOS Design', 3),
        ('ECT003', 'Biomedical Engineering', 3),
        ('ECT004', 'Mechatronics', 3),
        ('ECT005', 'Mixed Signal Design', 3),
        ('ECT006', 'Molecular Electronics', 3),
        ('ECT007', 'Nano-Technology', 3),
        ('ECT008', 'Network Synthesis', 3),
        ('ECT009', 'Non-Linear Integrated Circuit', 3),
        ('ECT010', 'Opto Electronic Devices', 3),
        ('ECT011', 'Solar PhotoVoltaics', 3),
        ('ECT012', 'General Purpose Interface Bus Measurement Technique', 3),
        ('ECT013', 'Quantum Devices and Computing', 3),
        ('ECT014', 'Radio Frequency Design', 3),
        ('ECT015', 'SCADA', 3),
        ('ECT016', 'System Design', 3),
        ('ECT017', 'VLSI Technology', 3),
        ('ECT031', 'Error Control Codes', 3),
        ('ECT032', 'Information Theory', 3),
        ('ECT033', 'Millimeter Wave Communication', 3),
        ('ECT034', 'Optical Communication', 3),
        ('ECT035', 'Radar Systems', 3),
        ('ECT036', 'Smart Grid Communication', 3),
        ('ECT037', 'Telemedicine', 3),
        ('ECT038', 'TV Engineering', 3),
        ('ECT039', '5G/6G Communication', 3),
        ('ECT061', 'Advance Microprocessors', 3),
        ('ECT062', 'Artificial Intelligence and Machine Learning', 3),
        ('ECT063', 'Computer and Network Security', 3),
        ('ECT064', 'Design and Analysis of Algorithms', 3),
        ('ECT065', 'GIS and Remote Sensing', 3),
        ('ECT066', 'Image Processing', 3),
        ('ECT067', 'Multimedia Information Systems', 3),
        ('ECT068', 'Python Programming', 3),
        ('ECT069', 'Real Time Systems', 3),
        ('ECT070', 'Software Engineering', 3),
        ('ECT071', 'Visual Programming', 3),
        ('EET081', 'Advanced Power Electronics', 3, 'ELE'),
        ('EET082', 'Power Systems', 3, 'ELE'),
        ('MAT083', 'Discrete Mathematics', 3, 'MAT'),
        ('MAT084', 'Fuzzy Logic and Neural Networks', 3, 'MAT'),
        ('MAT085', 'Numerical Analysis and Techniques', 3, 'MAT'),
        ('MAT086', 'Optimization Techniques', 3, 'MAT'),
        ('HST087', 'HR Management', 3, 'HST'),
        ('HST088', 'IT in Management', 3, 'HST'),
    ]),
    ('MME', 'ELECTIVE', [
        ('MMT001', 'Advanced Manufacturing Processes', 3),
        ('MMT002', 'Physical Metallurgy of Light Metals and Alloys', 3),
        ('MMT005', 'Composite Materials', 3),
        ('MMT006', 'High Temperature Materials', 3),
        ('MMT007', 'Selection and Properties of Materials', 3),
        ('MMT008', 'Tribology of Engineering Materials', 3),
        ('MMT009', 'Science and Technology of Thin Films', 3),
        ('MMT010', 'Thermo-mechanical Processing', 3),
        ('MMT050', 'Thermal Analysis and Spectroscopy', 3),
        ('MMT051', 'Fuels, Furnaces and Refractories', 3),
        ('MMT054', 'Failure Analysis', 3),
        ('MMT055', 'Alternate Methods of Iron Making', 3),
        ('MMT056', 'Introduction to Multicomponent and High Entropy Alloys', 3),
        ('MMT057', 'Bio-Materials', 3),
    ]),
    ('MME', 'HONORS', [
        ('MMT003', 'Introduction to Energy Materials', 3),
        ('MMT004', 'Transport Phenomena in Materials Engineering', 3),
        ('MMT011', 'Additive Manufacturing', 3),
        ('MMT012', 'Creep, Fatigue & Fracture', 3),
        ('MMT013', 'Nano Materials', 3),
        ('MMT014', 'Fundamentals of Electro-chemistry', 3),
        ('MMT015', 'Severe Plastic Deformation', 3),
        ('MMT052', 'Protective Coatings', 3),
        ('MMT053', 'Electron Microscopy', 3),
        ('MMT058', 'Secondary Steel Making', 3),
        ('MMT059', 'Smart Materials', 3),
        ('MMT060', 'Porous Materials', 3),
        ('MMT061', 'Advanced Continuous Casting', 3),
        ('MMT062', 'Dislocation and Plasticity', 3),
        ('MMT063', 'Surface Engineering', 3),
        ('MMT064', 'Fracture Mechanics', 3),
    ]),
    ('MME', 'OPEN_ELECTIVE', [
        ('MMTB1901', 'Electrical and Electronic Engineering Materials', 3),
        ('MMTB2902', 'Introduction to Materials Science & Engineering', 3),
        ('MMTB1951', 'Nanomaterials', 3),
        ('MMTB2952', 'Energy Materials', 3),
    ]),
    ('ELE', 'ELECTIVE', [
        ('EET001', 'Digital Signal Processing', 3),
        ('EET002', 'Renewable Power Generation', 3),
        ('EET003', 'Power Station Practice', 3),
        ('EET004', 'Distribution System Automation', 3),
        ('EET005', 'Advanced Control Systems', 3),
        ('EET006', 'Advanced Power Electronics', 3),
    ]),
    ('CSE', 'OPEN_ELECTIVE', [
        ('CSTB1901', 'Database Management Systems', 3),
        ('CSTB1902', 'Python Programming', 3),
        ('CSTB2951', 'Data Structures', 3),
        ('CSTB2952', 'Artificial Intelligence', 3),
    ]),
    ('CSE', 'ELECTIVE', [
        ('CST001', 'Simulation & Modeling', 3),
        ('CST002', 'Graph Theory', 3),
        ('CST003', 'Digital Signal Processing', 3),
        ('CST004', 'Multimedia Technology', 3),
        ('CST005', 'Logic Programming', 3),
        ('CST006', 'Embedded Systems', 3),
        ('CST007', 'Advanced Java & Android Programming', 3),
        ('CST008', 'System on Chip (SoC)', 3),
        ('CST009', 'Advanced Internet Technologies', 3),
        ('CST010', 'Wireless Communication', 3),
        ('CST011', 'Fault Tolerant Computing', 3),
        ('CST012', 'Image Processing', 3),
        ('CST013', 'System Design using HDL', 3),
        ('CST014', 'Real Time Systems', 3),
        ('CST015', 'Unix & Shell Programming', 3),
        ('CST016', 'High Speed Networks', 3),
        ('CST017', 'Advanced Algorithms', 3),
        ('CST018', 'Reconfigurable Computing', 3),
        ('CST019', 'Computer Vision', 3),
        ('CST020', 'Advanced Computer Networks', 3),
        ('CST021', 'Advanced Computer Graphics', 3),
        ('CST022', 'Advanced DBMS', 3),
        ('CST023', 'Advanced Computer Architecture', 3),
        ('CST024', 'Advanced Compilation Techniques', 3),
        ('CST025', 'Principles of Cryptography', 3),
        ('CST026', 'Neural Networks', 3),
        ('CST027', 'Pervasive Computing', 3),
        ('CST028', 'Distributed and Parallel Computing', 3),
        ('CST029', 'Cloud Computing', 3),
        ('CST030', 'Software Project Management', 3),
        ('CST031', 'Big Data', 3),
        ('CST032', 'Cyber laws and Forensics', 3),
        ('CST033', 'Expert Systems', 3),
        ('CST034', 'Mobile Computing', 3),
        ('CST035', 'Green Computing', 3),
        ('CST036', 'Introduction to Robotics', 3),
        ('CST037', 'Data Analytics', 3),
        ('CST038', 'Computational Biology', 3),
        ('CST039', 'Special topics in Computer Science', 3),
        ('CST040', 'System & Network Administration', 3),
        ('CST041', 'Pattern Recognition', 3),
        ('CST042', 'Natural Language Processing', 3),
        ('CST043', 'Quantum Computing', 3),
        ('CST044', 'Deep Learning', 3),
        ('CST045', 'Introduction to Data Science', 3),
        ('CST046', 'Internet of Things', 3),
        ('CST047', 'Advanced Cryptography', 3),
        ('CST048', 'Data Mining', 3),
        ('CST049', 'Advanced Graph Algorithms', 3),
        ('CST050', 'Advanced Java', 3),
        ('CST051', 'Machine Learning', 3),
        ('CST052', 'Computer Graphics', 3),
        ('CST053', 'Advanced Data Structures', 3),
        ('MTH707', 'Numerical Methods', 3, 'MAT'),
        ('MAT002', 'Operations Research', 3, 'MAT'),
    ]),
    ('CIV', 'OPEN_ELECTIVE', [
        ('CVTB1901', 'Quantity Surveying and Cost Evaluation', 3),
        ('CVTB2902', 'Building Materials and Construction', 3),
        ('CVTB1951', 'Environmental Engineering', 3),
        ('CVTB2952', 'Civil Engineering Drawing', 3),
    ]),
    ('CIV', 'ELECTIVE', [
        ('CVT355', 'Structural Analysis-III', 3),
        ('CVT356', 'Watershed Management', 3),
        ('CVT357', 'Railway and Airport Engineering', 3),
        ('CVT358', 'Construction Technology and Management', 3),
        ('CVT359', 'Concrete Technology', 3),
        ('CVT360', 'Building Information Modelling', 3),
        ('CVT361', 'Rock Mechanics and Tunnelling Technology', 3),
        ('CVT362', 'Photogrammetry and Digital Image Processing', 3),
        ('CVT401', 'Dynamics of Structures', 3),
        ('CVT402', 'Design of Reinforced Concrete Structures-II', 3),
        ('CVT403', 'Matrix Structural Analysis', 3),
        ('CVT404', 'Irrigation and Hydraulic Structures', 3),
        ('CVT405', 'Applied Hydrology', 3),
        ('CVT406', 'Fluvial Hydraulics', 3),
        ('CVT407', 'Ground Improvement Techniques', 3),
        ('CVT408', 'Earth Retaining Structures', 3),
        ('CVT409', 'Geotechnical Field Measurements', 3),
        ('CVT410', 'Intelligent Transportation Systems', 3),
        ('CVT411', 'Pavement Evaluation and Maintenance', 3),
        ('CVT412', 'Road Safety Analysis and Audit', 3),
        ('CVT451', 'Earthquake Resistant Design', 3),
        ('CVT452', 'Bridge Engineering', 3),
        ('CVT453', 'Design of Prestressed Concrete Structures', 3),
        ('CVT454', 'Instrumentation in Geotechnical Engineering', 3),
        ('CVT455', 'Hydropower Engineering', 3),
        ('CVT456', 'Environmental Engineering-II', 3),
        ('CVT457', 'Fundamentals of GIS and Remote Sensing', 3),
        ('CVT458', 'Risk and Reliability Analysis in Geotechnical Engineering', 3),
        ('CVT459', 'Foundation Analysis', 3),
        ('CVT460', 'Disaster Management', 3),
        ('CVT461', 'Construction Safety Management', 3),
        ('CVT462', 'Pavement Analysis and Design', 3),
    ]),
    ('CIV', 'HONORS', [
        ('CVT306', 'Engineering Seismology', 3),
        ('CVT307', 'Numerical Methods in Civil Engineering', 3),
        ('CVT308', 'Hydrometeorology', 3),
        ('CVT363', 'Architecture and Town Planning', 3),
        ('CVT364', 'Solid Waste Management', 3),
        ('CVT365', 'Resource Planning in Construction', 3),
        ('CVT413', 'Durability of Concrete Structures', 3),
        ('CVT414', 'Urban Hydrology', 3),
        ('CVT415', 'Geosynthetics in Civil Engineering', 3),
        ('CVT416', 'Soil Dynamics', 3),
        ('CVT417', 'Design of Special Structures', 3),
        ('CVT418', 'Offshore Renewable Energy', 3),
        ('CVT419', 'Finite Element Methods in Civil Engineering', 3),
        ('CVT420', 'Advanced Steel Design', 3),
        ('CVT421', 'Construction Laws and Claims', 3),
        ('CVT463', 'Hazardous Waste Management', 3),
        ('CVT464', 'Design of Masonry Structures', 3),
        ('CVT465', 'Design of Traffic Facilities', 3),
        ('CVT466', 'Traffic Flow Theories', 3),
        ('CVT467', 'Landfill Engineering', 3),
        ('CVT468', 'Pre-Engineered and Pre-Fabricated Structures', 3),
        ('CVT469', 'Transport Economics and Evaluation', 3),
        ('CVT470', 'Uncertainty Analysis in Engineering', 3),
    ]),
    ('ALL', 'OPEN_ELECTIVE', [
        ('MATEL01', 'Applied Statistics', 3, 'MAT'),
    ]),
]


# ---------------------------------------------------------------------------
# Special Institute Buckets + Non-Overlapping Initial Canonical Aliases
# ---------------------------------------------------------------------------

SPECIAL_SUBJECTS = [
    {
        'code': 'MISC',
        'title': 'Miscellaneous / Unassigned',
        'offering_department': 'GEN',
        'course_kind': 'MISC',
        'is_elective': False,
        'credits': 0,
    },
]

# Every alias here must normalize to a globally unique key (non-overlapping across subjects).
CANONICAL_ALIASES = [
    # Common 1st year & scheme-code discrepancies
    ('HST102', 'Advanced English and Communication Skills', 'HST1012'),
    ('CVT102', 'Engineering Drawing', 'ED'),
    ('CVT102', 'Engineering Drawing', 'CVT101ED'),
    ('CVT101', 'Engineering Mechanics', 'EM'),
    ('CVT101', 'Engineering Mechanics', 'CVT102EM'),
    ('EET101', 'Basic Electrical Engineering', 'BEE'),
    ('ITT101', 'Computer Programming', 'CP'),
    ('CHT102', 'Environmental Studies', 'EVS'),
    ('MET101', 'Elements of Mechanical Engineering', 'EME'),
    ('MAT002', 'Operations Research', 'MAT02'),
    # CSE Core Colloquial Aliases
    ('CST201', 'Object Oriented Programming', 'OOP'),
    ('CST201', 'Object Oriented Programming', 'OOPS'),
    ('CST203', 'Database Management Systems', 'DBMS'),
    ('CST205', 'Software Engineering', 'SE'),
    ('MAT207', 'Discrete Mathematics', 'DM'),
    ('CST250', 'Data Structures', 'DSA'),
    ('CST250', 'Data Structures', 'DS'),
    ('CST252', 'Internet & Web Technologies', 'IWT'),
    ('CST253', 'Theory of Computation', 'TOC'),
    ('ECT251', 'Digital Electronics & Logic Design', 'DELD'),
    ('ECT251', 'Digital Electronics & Logic Design', 'DLD'),
    ('MAT217', 'Probability & Statistics', 'P&S'),
    ('MAT217', 'Probability & Statistics', 'PROBSTAT'),
    ('HST058', 'Project Management', 'POM'),
    ('HST058', 'Project Management', 'PM'),
    ('CST306', 'Design & Analysis of Algorithms', 'DAA'),
    ('CST307', 'Microprocessor', 'MP'),
    ('CST309', 'Operating Systems', 'OS'),
    ('CST354', 'Artificial Intelligence', 'AI'),
    ('CST356', 'Computer Networks', 'CN'),
    ('CST358', 'Computer Organization & Architecture', 'COA'),
    ('CST412', 'Network Security', 'NS'),
    ('CST414', 'Compiler Design', 'CD'),
    # ITE Core Disambiguated Aliases
    ('ITT301', 'Design and Analysis of Algorithms', 'DAAIT'),
    ('ITT253', 'Database Management System', 'DBMSIT'),
    ('ITT251', 'Operating Systems', 'OSIT'),
    ('ITT352', 'Machine Learning', 'ML'),
    ('CST042', 'Natural Language Processing', 'NLP'),
    ('CST044', 'Deep Learning', 'DL'),
    ('CST046', 'Internet of Things', 'IOT'),
    # ECE / ELE / MEC / CHE / CIV / MME High-Frequency Aliases
    ('ECT203', 'Signals and Systems', 'SNS'),
    ('ECT253', 'Applied EMF & Waves', 'EMF'),
    ('ECT350', 'Digital Signal Processing', 'DSP'),
    ('ECT351', 'VLSI Design', 'VLSI'),
    ('EET201', 'Electric Circuit Analysis', 'ECA'),
    ('EET303', 'Power Electronics', 'PE'),
    ('MET201', 'Mechanics of Materials-I', 'SOM1'),
    ('MET251', 'Mechanics of Materials-II', 'SOM2'),
    ('MET252', 'Theory of Machines-I', 'KOM'),
    ('MET302', 'Theory of Machines-II', 'TOM2'),
    ('MET204', 'Engineering Thermodynamics', 'THERMO'),
    ('CET250', 'Chemical Reaction Engineering-I', 'CRE1'),
    ('CVT201', 'Structural Analysis-I', 'SA1'),
    ('CVT301', 'Design of Reinforced Concrete Structures-I', 'RCC1'),
    ('CVT303', 'Geotechnical Engineering-I', 'GEOTECH1'),
    ('MATEL01', 'Applied Statistics', 'APPSTAT'),
]


def build_scheme_records() -> tuple[list[dict], list[dict], list[tuple[tuple[str, str], str]]]:
    """
    Expand declarative curriculum tables into deduplicated Subject specs,
    CourseOffering mappings, and Canonical Alias tuples.
    """
    subjects_by_key: dict[tuple[str, str], dict] = {}
    offerings_seen: set[tuple[tuple[str, str], str, int | None]] = set()
    offerings: list[dict] = []

    def _register_subject(
        code: str,
        title: str,
        dept: str,
        course_kind: str,
        is_elective: bool,
        credits: int,
    ) -> tuple[str, str]:
        k = _key(code, title)
        if k not in subjects_by_key:
            subjects_by_key[k] = {
                'code': k[0],
                'title': title.strip(),
                'offering_department': dept,
                'course_kind': course_kind,
                'is_elective': is_elective,
                'credits': credits,
            }
        return k

    def _register_offering(
        subject_key: tuple[str, str],
        branch: str,
        semester: int | None,
        offering_role: str,
    ) -> None:
        uniq = (subject_key, branch, semester)
        if uniq in offerings_seen:
            return
        offerings_seen.add(uniq)
        offerings.append({
            'subject_key': subject_key,
            'branch': branch,
            'semester': semester,
            'offering_role': offering_role,
        })

    # 1. Year 1 Semesters 1 & 2 across Group A & Group B
    for sem, entries in ((1, YEAR1_SEM1_ALL), (2, YEAR1_SEM2_ALL)):
        for code, title, credits, dept, kind, role in entries:
            sk = _register_subject(code, title, dept, kind, False, credits)
            for branch in ALL_BRANCHES:
                _register_offering(sk, branch, sem, role)

    for branches, sem, entries in (
        (YEAR1_GROUP_A_BRANCHES, 1, YEAR1_SLOT_A1_B2),
        (YEAR1_GROUP_B_BRANCHES, 2, YEAR1_SLOT_A1_B2),
        (YEAR1_GROUP_B_BRANCHES, 1, YEAR1_SLOT_B1_A2),
        (YEAR1_GROUP_A_BRANCHES, 2, YEAR1_SLOT_B1_A2),
    ):
        for code, title, credits, dept, kind, role in entries:
            sk = _register_subject(code, title, dept, kind, False, credits)
            for branch in branches:
                _register_offering(sk, branch, sem, role)

    # 2. Semesters 3-8 per branch
    for branch, sems in BRANCH_SEMESTER_COURSES.items():
        for sem, entries in sems.items():
            for entry in entries:
                code = entry[0]
                title = entry[1]
                credits = entry[2]
                dept = entry[3] if len(entry) >= 4 else branch
                role = _infer_offering_role('CORE', code, title, entry[4] if len(entry) >= 5 else None)
                sk = _register_subject(code, title, dept, 'CORE', False, credits)
                _register_offering(sk, branch, sem, role)

    # 3. Electives (Program, Honors, Open Electives) kept separate from strict Year/Sem
    for branch, kind, entries in ELECTIVE_GROUPS:
        for entry in entries:
            code = entry[0]
            title = entry[1]
            credits = entry[2] if len(entry) >= 3 else 3
            dept = entry[3] if len(entry) >= 4 else branch
            offering_branch = 'ALL' if kind == 'OPEN_ELECTIVE' else branch
            sk = _register_subject(code, title, dept, kind, True, credits)
            _register_offering(sk, offering_branch, None, kind)

    # 4. Special fallback subjects (MISC)
    for spec in SPECIAL_SUBJECTS:
        _register_subject(
            spec['code'],
            spec['title'],
            spec['offering_department'],
            spec['course_kind'],
            spec['is_elective'],
            spec['credits'],
        )

    # 5. Canonical Aliases
    aliases = [(_key(code, title), alias) for code, title, alias in CANONICAL_ALIASES]

    return list(subjects_by_key.values()), offerings, aliases
