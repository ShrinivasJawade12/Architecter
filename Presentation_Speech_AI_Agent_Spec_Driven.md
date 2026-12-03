# Speaker script: Project Architect (rapid development, about 15 minutes)

Deck: `Project_Architect_AI_Agent_Spec_Driven_Hackathon_2026.pptx`, 13 slides, about 15.5 minutes. The same words are in each slide's speaker notes. For the demo slide, follow `Showcase_Walkthrough_Script.md`.

**Main message:** idea to tested software in hours, not weeks, with a person approving every step.

**Words to keep simple:** checklist = the spec · numbered item = requirement ID · checkpoint = gate · AI helper = agent.

## Slide 1: From idea to working software in hours, not weeks  _(~0.5 min)_

Good morning. We are Shrinivas Jawade and Aniket Wagh from Solutions and Delivery. Our project is called Project Architect, and it is about one thing: rapid development. You describe an idea in one sentence, and a team of AI helpers takes it from a plan to a design, to working code and tests, in hours instead of weeks. And a person approves every step, so speed never comes at the cost of quality. Let me show you why this matters, how it works, and then a demo.

## Slide 2: Getting from an idea to working software takes too long  _(~1.25 min)_

Here is the problem: building software takes too long before anything works. Just writing the requirements, the design and the plan can take days or weeks, before a single line of code. Every project starts from a blank page, even when we have built something similar before. People wait for each other at every step. And when the client changes their mind, plans and code are redone by hand. A typical idea takes two to three weeks to reach a first working version. Our estimate, which we will check in a pilot. We want to bring that down to hours.

## Slide 3: AI helpers do the heavy lifting, so you move fast  _(~1 min)_

Our solution is a team of AI helpers that does the heavy lifting, so the team moves fast. It has three parts. First, one shared checklist: every request gets a number, so nothing has to be explained twice. Second, an AI helper for each role, planning, design, development and testing, each following the same fixed rules, so you never start from a blank page. Third, a person approves each step, so speed never costs quality. The result: a plan in minutes, a design within the hour, and working, tested code the same day.

## Slide 4: Every request gets a number, and we follow it to the end  _(~1.25 min)_

This is the heart of the idea. On the left is part of a real checklist our AI writes. REQ-2 is one thing the client wants: students take a quiz. Under it are short, clear rules, each with its own number. For example, AC-2.1: when a student submits, the system must show the score. NFR-1 is about speed: the score must appear in under a second. Each line can be tested. On the right, every numbered item is followed through design, building and testing. So the question 'did we test everything?' becomes a simple progress bar instead of a meeting.

## Slide 5: Four AI helpers, with a checkpoint between each  _(~1 min)_

Here is how it works. There are four AI helpers, one after another. The product helper asks you a few questions and writes the checklist. The architect helper designs how the system fits together. The developer helper breaks the work into small tasks. And the tester helper writes the code and the tests, and actually runs them. Between each helper there is a checkpoint. The tool checks that every item on the checklist is covered, and then a person approves. If anything is missing, the next step stays locked.

## Slide 6: Nothing moves forward until the checklist is complete  _(~1 min)_

The checkpoints are what make this trustworthy. It's not just an approve button: the tool really checks the work. Check one: every request is written clearly and has a number. Check two: every number appears in the design. Check three: every number has a task. Check four: every number has a test, and the tests pass. If a check fails, one click asks the AI to redo the step, with a list of exactly what's missing. A person can skip a check if they really need to, but their name is recorded. And while the plan is still being written, nobody can change the code.

## Slide 7: Every AI helper checks its own work before you see it  _(~1.25 min)_

Most AI tools give you the first answer they come up with. Ours checks its own work first. Each helper works in five steps. It makes a to-do list. It looks things up on the web and reads the real guides. It writes a first version. Then four AI reviewers score it out of ten: is everything on the checklist covered, will it work, is it safe, and is anything missing? Then it fixes the problems and scores again, and it keeps whichever version is better. It repeats until the score reaches eight out of ten, or twice at most. In a real test run, the design went from 5.8 to 7 out of 10, and the reviewers caught real mistakes, like a comment that was never actually sent. If it still can't pass, the checkpoint stops it and a person decides.

## Slide 8: Changes are handled in minutes, not meetings  _(~1 min)_

Now the problem everyone knows: the client changes their mind halfway through. With our tool, you just type the change in plain words. The AI updates the checklist: new items get new numbers, and existing numbers never change, so nothing gets mixed up or lost. Before anything happens, you see exactly what is affected: which parts of the design, which tasks and which tests need updating. You approve, it is saved as version two with your name, and every checkpoint runs again. What usually takes a meeting takes a couple of minutes.

## Slide 9: Use it in the browser or in the code editor  _(~0.75 min)_

You can use it in three ways. Most people will use it in the browser, step by step, with the progress bars and checkpoints. Developers can use exactly the same steps from inside their code editor, with Claude Code. And it can run from a command line for automation. All three work on the same project, with the same checklist and the same history. At the end you get everything in one package: the checklist, the design, the task list, working code with tests, and a test report. It runs on free, open-source AI models from NVIDIA, with backups if one is unavailable.

## Slide 10: From one sentence to tested software  _(~4.5 min)_

Now let me show you. This is a recorded run, so the demo doesn't depend on the Wi-Fi; the live tool does exactly the same thing. I'll type one sentence: transcribe new podcast episodes and email me a summary. The product helper asks a few questions. Then the checklist appears with numbered requirements, and I approve it. Next, watch the design helper plan, look things up, review its own work and fix it. Then the tasks, the code and the tests, with the progress bars filling up. Then I'll change my mind and ask it to also post to Slack, and you'll see exactly what is affected. And at the end, everything is built, tested and ready to download.

## Slide 11: What we expect (to be checked in a pilot)  _(~0.75 min)_

Why it matters. These are our targets, which we'll check in a pilot. About 70 percent faster from an idea to an approved plan and design: from two or three days down to a few hours. 15 to 20 hours of developer time saved on each project. Every client request tracked all the way to a test, with every decision recorded. And we'd like to try it on one real Academian project within 30 days.

## Slide 12: What works today, and what comes next  _(~0.75 min)_

To be clear about what's real: everything on the left works in our prototype today. That's the four AI helpers with checkpoints, the numbered checklist with progress bars, the one-click fix, the self-checking, handling changes, and using it from the browser or the code editor. On the right is what comes next: control over which files each role can change, a helper for releasing the software, ready-made packs for other kinds of projects, and a shared library so every team benefits when we improve a helper.

## Slide 13: Idea to tested software in hours, not weeks.  _(~0.5 min)_

To sum up: Project Architect takes you from an idea to tested software in hours, not weeks. AI helpers do the planning, the design, the coding and the testing. They check their own work, and a person approves every step, so we go fast without losing quality. Our ask is simple: one pilot project in the next 30 days. Thank you. We are happy to take questions.
