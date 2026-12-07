import altair as alt
import streamlit as st
from snowflake.snowpark.context import get_active_session

from queries import QUERIES

st.set_page_config(page_title="ODI Cricket Analytics", layout="wide")
st.title("ODI Cricket Analytics")
st.caption("Cricsheet ODI matches in Snowflake. Runs and wickets exclude super overs.")

session = get_active_session()
overview = session.sql(QUERIES["overview"]).collect()[0]
for column, label in zip(st.columns(3), ("Matches", "Runs", "Bowler-credited wickets")):
    column.metric(label, f"{int(overview[label]):,}")


def render_bar(query, category, measure, color):
    data = session.sql(QUERIES[query]).to_pandas()
    if data.empty:
        st.info("No results for this chart.")
        return
    if data[category].duplicated().any():
        # Preserve separate players who share a display name.
        data[category] = [f"{name} ({rank})" for rank, name in enumerate(data[category], 1)]
    chart = (
        alt.Chart(data)
        .mark_bar(color=color, cornerRadiusEnd=4)
        .encode(
            x=alt.X(f"{measure}:Q", title=measure, axis=alt.Axis(tickMinStep=1)),
            y=alt.Y(f"{category}:N", title=None, sort=data[category].tolist()),
            tooltip=[category, measure],
        )
        .properties(height=max(160, len(data) * 27))
    )
    st.altair_chart(chart, use_container_width=True)


batting, bowling = st.columns(2)
with batting:
    st.subheader("Top 10 batters")
    render_bar("batters", "Batter", "Runs", "#087E8B")
with bowling:
    st.subheader("Top 10 bowlers")
    render_bar("bowlers", "Bowler", "Wickets", "#6554C0")

wins, scoring = st.columns(2)
with wins:
    st.subheader("Wins by team")
    render_bar("wins", "Team", "Wins", "#087E8B")

with scoring:
    st.subheader("Yearly total runs")
    data = session.sql(QUERIES["scoring"]).to_pandas()
    if data.empty:
        st.info("No yearly scoring data.")
    else:
        chart = (
            alt.Chart(data)
            .mark_line(color="#6554C0", point=True)
            .encode(
                x=alt.X("Year:O", title="Year", sort="ascending", axis=alt.Axis(labelAngle=0)),
                y=alt.Y("Runs:Q", title="Total runs"),
                tooltip=["Year:O", "Runs:Q"],
            )
            .properties(height=280)
        )
        st.altair_chart(chart, use_container_width=True)
