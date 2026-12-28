# Vision

Open Hansard is a public website, openhansard.sg, and the database behind it. It makes Hansard, the official written record of Singapore's Parliament from 1955 to today, easy to browse and search.

The site should work for someone who knows nothing about Parliament. By clicking around openhansard.sg, a visitor should be able to understand how Parliament works without even going to the Parliament website.

## Who it is for

The site is for people who know nothing about Parliament and for people who already read Hansard. Readers should be able to use openhansard.sg to:

- Find what a Member of Parliament (MP) said and share it with others.
- Look up their own MP.
- Quote a paragraph from a debate in an article.
- Find the debates behind a law, as a lawyer does when reading it for its purpose.
- Check whether a speech really belongs to the person named above it.

Researchers studying political history at scale are the other audience. The database is not published because Parliament's terms of use require written permission to reproduce it, though researchers can build most of their own copy using the project's tools.

## Scope

Open Hansard collects the record and sorts it so a reader can browse it, such as what a member spoke on and what they criticised in Parliament. It publishes no analysis, and leaves these out even where the data would support them:

- Comparing parties with each other.
- Ranking members or parties by a measure, such as how often someone speaks.
- Tracing how a member's views shifted over the years.

The test is whether the site sorts what the record prints or draws a conclusion from it. Listing a member's speeches by date is in scope, while summarising how their stand changed is not. Counting votes in a recorded vote by party on that day is also in scope because it draws no conclusion. Researchers who want that analysis can run it on their own copy.

The project is non-partisan on purpose. Its maintainers hold political views, and any analysis they published would carry those views in what it measured and how it framed the result. A reader who saw one side favoured would have reason to doubt the record beside it. The site's colour scheme avoids party colours for the same reason.

## What the record should hold

The database aims to give readers and researchers a complete, reliable archive.

- **Complete coverage.** Collect every published record across every Parliament, with no gaps, so the archive covers the full history.
- **Readable text.** Turn Parliament's pages into clean text without losing what was said, so debates are easy to read and search.
- **Every speech credited.** Split debates into speeches in spoken order, aiming to credit every word uttered in Parliament to the person who said it, even procedural speeches. Leave a line uncredited when the record does not show who spoke.
- **One profile per member.** Tie every speech and attendance record to one person using Parliament's member list and recorded party changes, so readers can follow a member over time.
- **Each day's details.** Record attendance, permissions to be absent, debate sections, speeches in languages other than English, and papers attached to each day.
- **Bills and their debates.** Hold every proposed law (a Bill), its number, its debates, and a link to its text where a free copy exists online. Link passed Bills to the laws they became, pointing to official sites rather than hosting current law.
- **Measured accuracy.** Measure how accurate the record is, so mistakes show up early.

## How the project works

These habits guide how the project builds the record and keeps it current.

- **Original records first.** Store Parliament's records as received and build speeches and links from them, so the original text is always recoverable.
- **No guessed links.** A wrong link is worse than no link. When the record or rules cannot confirm a speaker, Bill, or law link, the project leaves it unlinked.
- **Polite collection.** Fetch records one request at a time with pauses, slowing down when Parliament's servers push back.
- **Hand checks.** Automated checks cannot prove a speech has the right speaker or lost no words. The project improves its rules in measured steps and checks samples by hand against the original text.
- **Routine upkeep.** Add new parliamentary days in small steps as Parliament publishes them, without rebuilding from scratch. Upkeep keeps daily updates running, fixes mistakes readers report, and handles requests to take down a report.

[progress.md](progress.md) tracks coverage, quality checks, and open work.
