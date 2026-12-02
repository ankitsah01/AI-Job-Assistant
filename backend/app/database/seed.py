from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.email_template import EmailTemplate
from app.models.profile import CandidateProfile


def seed_initial_data(db: Session) -> CandidateProfile:
    """Seed editable initial candidate profile and default template if absent.

    Never seeds fake job opportunities or mock applications.
    """
    profile = db.scalar(select(CandidateProfile).limit(1))
    if profile is None:
        profile = CandidateProfile(
            full_name="Ankit Raj",
            email="ankitraj727706@gmail.com",
            phone="+91 9525071866",
            location="Noida, Uttar Pradesh, India",
            education="B.Tech in Artificial Intelligence and Data Science, Delhi Technical Campus, GGSIPU (2022–2026)",
            experience=[
                {
                    "organization": "Madhav Immigration Pvt. Ltd.",
                    "role": "Full Stack Engineer",
                    "duration": "Current / Recent",
                    "highlights": [],
                },
                {
                    "organization": "DRDO – Institute for Systems Studies and Analyses (ISSA)",
                    "role": "Java Full-Stack Developer Intern",
                    "duration": "6 months",
                    "highlights": [],
                },
            ],
            projects=[
                {
                    "name": "Bharat AI Wealth",
                    "description": "AI-based wealth management platform",
                    "url": "https://www.bharataiwealth.com/",
                },
                {
                    "name": "AI Chatbot / AI Agent",
                    "description": "Conversational AI assistant and automation agent",
                    "url": None,
                },
                {
                    "name": "Facial Emotion-Based Music Recommendation System",
                    "description": "Emotion recognition system recommending music tracks",
                    "url": None,
                },
                {
                    "name": "Booking Insights Dashboard",
                    "description": "Analytics dashboard for booking metrics and insights",
                    "url": None,
                },
            ],
            skills=[
                "Java",
                "Spring Boot",
                "JavaScript",
                "React.js",
                "Node.js",
                "Python",
                "FastAPI",
                "MySQL",
                "PostgreSQL",
                "REST APIs",
                "HTML",
                "CSS",
                "Git",
                "WordPress",
                "AI automation",
            ],
            github_url="https://github.com/ankitraj111",
            portfolio_url="https://www.bharataiwealth.com/",
            linkedin_url="https://www.linkedin.com/in/ankit-raj-9ba726259/",
            target_roles=[
                "Java Developer",
                "Spring Boot Developer",
                "Backend Developer",
                "Full Stack Developer",
                "Software Engineer",
                "React Developer",
                "AI Automation Engineer",
                "AI Agent Developer",
                "Python Developer",
            ],
            preferred_locations=[
                "Noida",
                "Delhi NCR",
                "Gurugram",
                "Bengaluru",
                "Hyderabad",
                "Pune",
            ],
            experience_preference="Fresher / 0–1 year",
            min_salary_inr=30000,
            max_salary_inr=100000,
            salary_negotiable=True,
            work_modes=["Remote", "Hybrid", "On-site"],
            daily_send_limit=10,
            company_cooldown_days=30,
            primary_source_of_truth="profile",
        )
        db.add(profile)
        db.commit()
        db.refresh(profile)

    default_tpl = db.scalar(select(EmailTemplate).where(EmailTemplate.is_default.is_(True)).limit(1))
    if default_tpl is None:
        default_tpl = EmailTemplate(
            name="Standard Engineering Application",
            category="general",
            subject_template="Application for {{job_title}} – {{full_name}}",
            body_template=(
                "Dear {{recipient_name}},\n\n"
                "I am writing to express my interest in the {{job_title}} position at {{company_name}}. "
                "With hands-on experience across {{matched_skills}}, including my Java Full-Stack Developer "
                "internship at DRDO (ISSA) and Full Stack Engineering work at Madhav Immigration Pvt. Ltd., "
                "I would welcome the opportunity to contribute to your team.\n\n"
                "Best regards,\n"
                "{{full_name}}\n"
                "Phone: {{phone}}\n"
                "GitHub: {{github_url}}\n"
                "Portfolio: {{portfolio_url}}\n"
                "LinkedIn: {{linkedin_url}}"
            ),
            is_default=True,
        )
        db.add(default_tpl)
        db.commit()

    return profile
