# Exam Prep slide sources (CSE-4877 / CSE-4878)

This folder is the **only** allowed course source for the Exam Prep add-on.

Put the seven chapter slide PDFs here, named exactly:

```
exam-prep-source/Chapter_1.pdf
exam-prep-source/Chapter_2.pdf
exam-prep-source/Chapter_3.pdf
exam-prep-source/Chapter_4.pdf
exam-prep-source/Chapter_5.pdf
exam-prep-source/Chapter_6.pdf
exam-prep-source/Chapter_7.pdf
```

Chapters 1–3 are the midterm; chapters 4–7 are the final.

The app does **not** read these files at startup and does not ship any past-paper
questions or material from outside the slides. It indexes them **on demand**:
when the index is built, each PDF is extracted and its study note, worked
examples, important questions and key points are generated from that slide text
only and saved to `data/exam_source.json`. Rebuild the index whenever the slide
files change. If any of the seven PDFs is missing, the app asks you to place them
here first instead of inventing content.
