// Single-page, ATS-parseable Typst resume template
// Compile from project root: typst compile --root . templates/resume_template.typ output/tailored_resumes/out.pdf

#let data = json("/data/tailored_resume.json")

#set page(
  paper: "us-letter",
  margin: (x: 0.48in, y: 0.42in),
)

#set text(
  font: ("Calibri", "Segoe UI", "Liberation Sans", "DejaVu Sans"),
  size: 9.5pt,
  fill: rgb("#111827"),
)

#set par(leading: 0.5em, spacing: 0.45em)

#let section-header(title) = {
  v(5pt)
  text(size: 10.5pt, weight: "bold", fill: rgb("#0f172a"))[#upper(title)]
  v(-4pt)
  line(length: 100%, stroke: 0.75pt + rgb("#334155"))
  v(2pt)
}

// Header
#align(center)[
  #text(size: 16pt, weight: "bold", fill: rgb("#0f172a"))[#data.header.name]
  #v(-3pt)
  #text(size: 9pt, fill: rgb("#334155"))[
    #data.header.location
    #h(6pt) | #h(6pt)
    #link("mailto:" + data.header.email)[#data.header.email]
    #h(6pt) | #h(6pt)
    #data.header.phone
    #h(6pt) | #h(6pt)
    #link(data.header.github)[#data.header.github.replace("https://", "")]
  ]
]

// Education
#section-header("Education")
#for edu in data.education [
  #grid(
    columns: (1fr, auto),
    [*#edu.institution* — #edu.degree],
    [#text(size: 9pt, fill: rgb("#475569"))[#edu.period]]
  )
  #if "roll_no" in edu and edu.roll_no != "" [
    #v(-2pt)
    #text(size: 8.5pt, fill: rgb("#475569"))[Roll No: #edu.roll_no (#edu.status)]
  ]
  #v(1pt)
]

// Technical Skills
#section-header("Technical Skills")
#for group in data.skills [
  *#group.category:* #group.items.join(", ") \
]

// Tailored Projects (Top 4)
#section-header("Projects")
#for proj in data.projects [
  #grid(
    columns: (1fr, auto),
    [*#proj.title*],
    [#text(size: 8.5pt, style: "italic", fill: rgb("#475569"))[#proj.tech_stack.join(", ")]]
  )
  #v(-2pt)
  #list(
    indent: 10pt,
    body-indent: 5pt,
    spacing: 2.5pt,
    ..proj.bullets.map(b => [#b])
  )
  #v(2pt)
]

// Certifications
#section-header("Certifications")
#list(
  indent: 10pt,
  body-indent: 5pt,
  spacing: 2.5pt,
  ..data.certifications.map(c => [#c])
)
