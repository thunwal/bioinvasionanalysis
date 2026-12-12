"""Start page: the method in one figure; every part of the figure leads to its page."""
import dash
from dash import dcc, html

from webapp import ui

dash.register_page(__name__, path="/", order=0, name="Overview", title="Overview")

# Clickable areas of the figure: (left, top, right, bottom) in the coordinates of its viewBox
FIGURE_WIDTH, FIGURE_HEIGHT = 1285, 1134
AREAS = [((735, 28, 1108, 372), "/cost", "1 Cost surface"),
         ((250, 5, 664, 372), "/observations", "2 Observation data"),
         ((240, 443, 538, 803), "/observations", "2 Observation data"),
         ((594, 443, 891, 778), "/thresholds", "3 Parameters"),
         ((946, 443, 1244, 778), "/thresholds", "3 Parameters"),
         ((600, 874, 1232, 1126), "/thresholds", "3 Parameters")]


def area(box, href, title):
    left, top, right, bottom = box
    return dcc.Link("", href=href, title=title, className="figure-area", style={
        "left": f"{left / FIGURE_WIDTH:.2%}", "top": f"{top / FIGURE_HEIGHT:.2%}",
        "width": f"{(right - left) / FIGURE_WIDTH:.2%}", "height": f"{(bottom - top) / FIGURE_HEIGHT:.2%}"})


layout = html.Div([
    html.H2("Overview"),
    dcc.Markdown("This app reconstructs how a non-native species may have spread. From observations and a cost "
                 "surface, it connects the observations by least-cost paths, delineates populations, and calculates "
                 "their expansion rates. The figure shows the methodology with the example *Megachile sculpturalis*. "),
    dcc.Link("Start: 1 Cost surface →", href="/cost", className="next"),
    html.Div(className="figure-scroll", children=html.Div(className="figure", children=[
        html.Img(src=dash.get_asset_url("methods_overview.svg"), alt=(
            "Workflow in four rows. Input: observation data and environmental suitability. Data preparation: "
            "reduce the observations to the cost surface resolution, and create the cost surface. Methods: sequential "
            "least-cost modelling, population delineation, distance regression. Output: populations and "
            "expansion rates.")),
        *[area(*a) for a in AREAS]])),
    html.P(["Figure: ", ui.paper_link(), "."], className="hint"),
])
