"""Marketing toolkit: on-brand renders in the right sizes, and the claims guardrail."""
import json
import re
import shutil
import subprocess

import pytest
from PIL import Image

from marketing.check_claims import check_text
from marketing.render import BRAND, render


def test_cards_and_carousel_render_in_brand_sizes(tmp_path):
    spec = {"assets": [
        {"name": "sq", "type": "card", "format": "square", "headline": "What ₹1 crore of idle stock costs"},
        {"name": "car", "type": "carousel", "format": "portrait",
         "slides": [{"headline": "One"}, {"headline": "Two"}, {"headline": "Three"}]},
    ]}
    made = {p.name: p for p in render(spec, tmp_path)}
    assert Image.open(made["sq.png"]).size == tuple(BRAND["formats"]["square"])
    assert Image.open(made["car_02.png"]).size == tuple(BRAND["formats"]["portrait"])
    assert len(re.findall(rb"/Type\s*/Page(?!s)", made["car.pdf"].read_bytes())) == 3


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_short_video_is_vertical_and_timed(tmp_path):
    spec = {"assets": [{"name": "reel", "type": "video", "format": "story", "seconds_per_slide": 2,
                        "slides": [{"headline": "One"}, {"headline": "Two"}]}]}
    (video,) = render(spec, tmp_path)
    probe = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=width,height:format=duration", "-of", "json", str(video)],
        capture_output=True, text=True, check=True).stdout)
    assert (probe["streams"][0]["width"], probe["streams"][0]["height"]) == (1080, 1920)
    assert 3.5 <= float(probe["format"]["duration"]) <= 4.5


def test_claims_guardrail_flags_invented_results_and_passes_honest_copy():
    assert check_text("Our clients saved ₹50 lakh. India's leading audit firm. Most factories hold dead stock.")
    assert any("synthetic" in p for p in check_text("Tested on 23 test registers, exact to the paisa."))
    assert any("CA" in p for p in check_text("Pay MSME suppliers on time under 43B(h)."))
    honest = ("At 22% a year, ₹1 crore of idle stock costs about ₹22 lakh. Our engine matched exact answers on "
              "23 synthetic test registers. Under 43B(h), check your own case with your CA.")
    assert check_text(honest) == []
