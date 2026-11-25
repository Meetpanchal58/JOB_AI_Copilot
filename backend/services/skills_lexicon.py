"""Technical skills lexicon for analytics, data science and applied AI roles.

Each entry: canonical name, aliases (lower-case, matched on word boundaries), and a domain. Domains drive
which existing skills are judged unrelated to a role (e.g. GenAI tools for a pure BA role).
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Skill:
    name: str
    domain: str
    aliases: tuple[str, ...] = ()

    def patterns(self) -> tuple[str, ...]:
        return (self.name.lower(),) + self.aliases


# domain "core" is never removed by tailoring
LEXICON: tuple[Skill, ...] = (
    # core
    Skill("Python", "core", ("python3",)),
    Skill("SQL", "core", ("structured query language", "t-sql", "pl/sql", "postgresql", "mysql", "sql server")),
    Skill("Excel", "core", ("ms excel", "microsoft excel", "advanced excel", "spreadsheets", "vlookup", "pivot tables")),
    Skill("Statistics", "core", ("statistical analysis", "statistical methods", "statistical")),
    # experimentation & analytics methods
    Skill("A/B Testing", "experimentation", ("a/b test", "a/b tests", "ab testing", "split testing", "experimentation",
                                              "controlled experiments", "online experiments")),
    Skill("Hypothesis Testing", "experimentation", ("hypothesis tests", "significance testing", "t-test", "chi-square")),
    Skill("Causal Measurement", "experimentation", ("causal inference", "causal analysis", "incrementality",
                                                     "test-vs-control", "test vs control", "holdout", "holdouts",
                                                     "difference-in-differences", "diff-in-diff", "uplift")),
    Skill("Pricing Analysis", "commercial", ("pricing analytics", "pricing", "price elasticity", "discount analysis",
                                             "promotions analysis", "markdown")),
    Skill("Commercial Analytics", "commercial", ("commercial analysis",)),
    Skill("Revenue Analytics", "commercial", ("revenue analysis", "revenue planning", "revenue management")),
    Skill("Funnel & Cohort Analysis", "product", ("funnel analysis", "cohort analysis", "funnel", "cohorts",
                                                   "conversion funnel", "retention analysis")),
    Skill("Customer Segmentation", "customer", ("segmentation", "rfm", "customer segments", "clustering customers")),
    Skill("Marketing Analytics", "marketing", ("campaign analytics", "campaign analysis", "marketing analysis")),
    Skill("Attribution Modelling", "marketing", ("attribution", "marketing attribution", "multi-touch attribution",
                                                  "attribution modeling")),
    Skill("Marketing Mix Modelling", "marketing", ("mmm", "marketing mix model", "media mix modelling",
                                                    "marketing mix modeling", "media mix modeling")),
    Skill("Forecasting", "forecasting", ("time series", "time-series", "demand forecasting", "forecast")),
    Skill("Regression Analysis", "stats", ("regression", "linear regression")),
    Skill("Product Analytics", "product", ("product analysis", "product metrics")),
    Skill("KPI Reporting", "bi", ("kpi", "kpis", "kpi dashboards", "metrics reporting", "business reporting")),
    Skill("Data Visualisation", "bi", ("data visualization", "visualisation", "visualization", "dashboarding",
                                       "dashboards", "dashboard")),
    Skill("Data Cleaning", "analytics", ("data wrangling", "data preparation", "data cleansing")),
    Skill("Root Cause Analysis", "analytics", ("rca",)),
    Skill("Fraud Analytics", "risk", ("fraud detection", "fraud")),
    Skill("Credit Risk", "risk", ("credit risk modelling", "risk analytics", "credit scoring")),
    # BI & product analytics tools
    Skill("Tableau", "bi"),
    Skill("Power BI", "bi", ("powerbi", "power-bi")),
    Skill("Looker", "bi", ("looker studio", "lookml")),
    Skill("Qlik", "bi", ("qlikview", "qlik sense")),
    Skill("Adobe Analytics", "product", ("omniture", "adobe clickstream")),
    Skill("Google Analytics", "product", ("ga4", "google analytics 4", "universal analytics")),
    Skill("AppsFlyer", "product"),
    Skill("Mixpanel", "product"),
    Skill("Amplitude", "product"),
    Skill("Clevertap", "product"),
    # languages & libraries
    Skill("R", "stats", ("r programming", "rstudio", "tidyverse")),
    Skill("SAS", "stats"),
    Skill("Pandas", "analytics"),
    Skill("NumPy", "analytics", ("numpy",)),
    Skill("Scikit-learn", "ml", ("sklearn", "scikit learn")),
    Skill("PyTorch", "ml", ("torch",)),
    Skill("TensorFlow", "ml", ("keras",)),
    Skill("DuckDB", "data_eng"),
    Skill("Git", "engineering", ("github", "version control")),
    Skill("PySpark", "data_eng", ("spark", "apache spark")),
    Skill("Scala", "data_eng"),
    # machine learning
    Skill("Machine Learning", "ml", ("ml models", "ml model", "machine-learning", "predictive modelling",
                                     "predictive modeling", "predictive models")),
    Skill("XGBoost", "ml"),
    Skill("LightGBM", "ml", ("lambdarank",)),
    Skill("Logistic Regression", "ml"),
    Skill("K-Means", "ml", ("kmeans", "k means")),
    Skill("Churn Prediction", "ml", ("churn model", "churn models", "churn modelling", "churn")),
    Skill("Recommender Systems", "ml", ("recommendation systems", "recommendation system", "recommender",
                                        "recommendations", "recommendation engine")),
    Skill("Feature Engineering", "ml"),
    Skill("Deep Learning", "ml", ("neural networks",)),
    Skill("NLP", "genai", ("natural language processing", "text classification", "text analytics")),
    # GenAI
    Skill("LLMs", "genai", ("llm", "large language models", "large language model", "gpt", "generative ai", "genai",
                            "gen ai")),
    Skill("RAG", "genai", ("retrieval augmented generation", "retrieval-augmented generation", "hybrid rag")),
    Skill("Agentic RAG", "genai", ("agentic ai", "ai agents", "multi-agent", "agents")),
    Skill("LangChain", "genai"),
    Skill("LangGraph", "genai"),
    Skill("OpenAI API", "genai", ("openai",)),
    Skill("Pinecone", "genai"),
    Skill("FAISS", "genai"),
    Skill("Sentence Embeddings", "genai", ("embeddings", "vector embeddings")),
    Skill("Prompt Engineering", "genai"),
    Skill("Vector Databases", "genai", ("vector database", "vector db", "vector store")),
    # data engineering & cloud
    Skill("AWS (Redshift, Fargate)", "cloud", ("aws", "amazon web services", "redshift", "amazon redshift", "fargate")),
    Skill("Redshift", "cloud", ("amazon redshift",)),
    Skill("GCP", "cloud", ("google cloud", "cloud run", "google cloud platform")),
    Skill("BigQuery", "cloud", ("big query",)),
    Skill("Azure", "cloud", ("microsoft azure",)),
    Skill("Snowflake", "cloud"),
    Skill("Databricks", "cloud"),
    Skill("ETL Pipelines", "data_eng", ("etl", "elt", "data pipelines", "data pipeline")),
    Skill("Airflow", "data_eng", ("apache airflow",)),
    Skill("dbt", "data_eng", ("data build tool",)),
    Skill("Docker", "engineering", ("containers", "containerization")),
    Skill("FastAPI", "engineering"),
    Skill("Hadoop", "data_eng", ("hive",)),
)

_BY_NAME = {s.name.lower(): s for s in LEXICON}


def _rx(term: str) -> re.Pattern[str]:
    t = re.escape(term.lower()).replace(r"\ ", r"[\s\-]+")
    return re.compile(r"(?<![a-z0-9])" + t + r"(?![a-z0-9])", re.I)


_PATTERNS: dict[str, list[re.Pattern[str]]] = {s.name: [_rx(p) for p in s.patterns()] for s in LEXICON}


def lookup(item: str) -> Skill | None:
    """Find the lexicon entry for a resume skill item (by name or alias)."""
    key = item.lower().strip()
    if key in _BY_NAME:
        return _BY_NAME[key]
    for s in LEXICON:
        if key in s.aliases:
            return s
    # "AWS (Redshift, Fargate)" style: match on the part before the bracket
    head = re.sub(r"\s*\(.*\)", "", key)
    return _BY_NAME.get(head)


def mentions(text: str, skill: Skill) -> str | None:
    """Return the matched snippet if text mentions the skill by name or alias."""
    for rx in _PATTERNS[skill.name]:
        m = rx.search(text or "")
        if m:
            return m.group(0)
    return None


def find_in_text(text: str) -> list[tuple[Skill, str]]:
    out = []
    for s in LEXICON:
        hit = mentions(text, s)
        if hit:
            out.append((s, hit))
    return out


def item_matches(item: str, skill: Skill) -> bool:
    """Does a resume skills item correspond to this lexicon skill?"""
    entry = lookup(item)
    if entry is not None:
        if entry.name == skill.name:
            return True
        # umbrella items: "AWS (Redshift, Fargate)" covers Redshift
        return bool(mentions(item, skill))
    return bool(mentions(item, skill))
