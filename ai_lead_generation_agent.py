import streamlit as st
import requests
import openai
from firecrawl import FirecrawlApp
from pydantic import BaseModel, Field
from typing import List
from composio_phidata import Action, ComposioToolSet
import json

# --------------- SCHEMAS ----------------

class QuoraUserInteractionSchema(BaseModel):
    username: str = Field(description="The username of the user who posted the question or answer")
    bio: str = Field(description="The bio or description of the user")
    post_type: str = Field(description="The type of post, either 'question' or 'answer'")
    timestamp: str = Field(description="When the question or answer was posted")
    upvotes: int = Field(default=0, description="Number of upvotes received")
    links: List[str] = Field(default_factory=list, description="Any links included in the post")

class QuoraPageSchema(BaseModel):
    interactions: List[QuoraUserInteractionSchema] = Field(description="List of all user interactions (questions and answers) on the page")


# --------------- OPENAI (OLD STYLE) ----------------

def generate_company_description(user_query: str, openai_api_key: str) -> str:
    openai.api_key = openai_api_key

    prompt = f"""
    Convert the following user requirement into a short 3–4 word company description:

    Input: {user_query}

    Output (ONLY 3–4 words):
    """

    response = openai.ChatCompletion.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": prompt}]
    )

    return response['choices'][0]['message']['content'].strip()


# --------------- FIRECRAWL SEARCH ----------------

def search_for_urls(company_description: str, firecrawl_api_key: str, num_links: int) -> List[str]:
    url = "https://api.firecrawl.dev/v1/search"
    headers = {
        "Authorization": f"Bearer {firecrawl_api_key}",
        "Content-Type": "application/json"
    }
    query1 = f"quora websites where people are looking for {company_description} services"

    payload = {
        "query": query1,
        "limit": num_links,
        "lang": "en",
        "location": "United States",
        "timeout": 60000,
    }

    response = requests.post(url, json=payload, headers=headers)

    if response.status_code == 200:
        data = response.json()
        if data.get("success"):
            results = data.get("data", [])
            return [result["url"] for result in results]
    return []


# --------------- FIRECRAWL SCRAPER ----------------

def extract_user_info_from_urls(urls: List[str], firecrawl_api_key: str) -> List[dict]:
    user_info_list = []
    firecrawl_app = FirecrawlApp(api_key=firecrawl_api_key)

    try:
        for url in urls:
            response = firecrawl_app.extract(
                [url],
                {
                    'prompt': 'Extract all user information including username, bio, post type (question/answer), timestamp, upvotes, and links.',
                    'schema': QuoraPageSchema.model_json_schema(),
                }
            )

            if response.get('success') and response.get('status') == 'completed':
                interactions = response.get('data', {}).get('interactions', [])
                if interactions:
                    user_info_list.append({
                        "website_url": url,
                        "user_info": interactions
                    })
    except Exception:
        pass

    return user_info_list


# --------------- FORMAT FLATTENED JSON ----------------

def format_user_info_to_flattened_json(user_info_list: List[dict]) -> List[dict]:
    flattened_data = []

    for info in user_info_list:
        website_url = info["website_url"]
        user_info = info["user_info"]

        for interaction in user_info:
            flattened_interaction = {
                "Website URL": website_url,
                "Username": interaction.get("username", ""),
                "Bio": interaction.get("bio", ""),
                "Post Type": interaction.get("post_type", ""),
                "Timestamp": interaction.get("timestamp", ""),
                "Upvotes": interaction.get("upvotes", 0),
                "Links": ", ".join(interaction.get("links", [])),
            }
            flattened_data.append(flattened_interaction)

    return flattened_data


# --------------- GOOGLE SHEETS USING COMPOSIO ----------------

def write_to_google_sheets(flattened_data: List[dict], composio_api_key: str) -> str:
    toolset = ComposioToolSet(api_key=composio_api_key)
    google_tool = toolset.get_tools(actions=[Action.GOOGLESHEETS_SHEET_FROM_JSON])[0]

    json_data = json.dumps(flattened_data, indent=2)

    response = google_tool.run(json_data)
    response_text = str(response)

    if "https://docs.google.com/spreadsheets/d/" in response_text:
        sheet_id = response_text.split("https://docs.google.com/spreadsheets/d/")[1].split("/")[0]
        return f"https://docs.google.com/spreadsheets/d/{sheet_id}"

    return None


# --------------- STREAMLIT UI ----------------

def main():
    st.title("🎯 AI Lead Generation Agent (Quora Auto-Lead Finder)")
    st.info("This AI Agent finds leads from Quora using Firecrawl, OpenAI, and Google Sheets.")

    with st.sidebar:
        st.header("🔐 API Keys")
        firecrawl_api_key = st.text_input("Firecrawl API Key", type="password")
        openai_api_key = st.text_input("OpenAI API Key", type="password")
        composio_api_key = st.text_input("Composio API Key", type="password")

        num_links = st.number_input("Number of links to search", min_value=1, max_value=10, value=3)

    user_query = st.text_area(
        "Describe the type of leads you want:",
        placeholder="Example: Looking for people searching for AI marketing tools",
    )

    if st.button("🚀 Generate Leads"):
        if not all([firecrawl_api_key, openai_api_key, composio_api_key, user_query]):
            st.error("Please fill ALL API keys and the query!")
            return

        with st.spinner("🎯 Converting query to short description..."):
            company_description = generate_company_description(user_query, openai_api_key)
            st.write("📌 Searching for:", company_description)

        with st.spinner("🔎 Searching Quora links..."):
            urls = search_for_urls(company_description, firecrawl_api_key, num_links)

        if urls:
            st.success("Links found!")
            for url in urls:
                st.write(url)

            with st.spinner("📥 Extracting user info..."):
                user_info_list = extract_user_info_from_urls(urls, firecrawl_api_key)

            with st.spinner("📦 Formatting data..."):
                flattened_data = format_user_info_to_flattened_json(user_info_list)

            with st.spinner("📤 Writing to Google Sheets..."):
                sheet_link = write_to_google_sheets(flattened_data, composio_api_key)

            if sheet_link:
                st.success("🎉 Completed Successfully!")
                st.markdown(f"[📄 View Google Sheet]({sheet_link})")
            else:
                st.error("Google Sheet link not generated.")
        else:
            st.warning("No URLs found for this topic.")


if __name__ == "__main__":
    main()
