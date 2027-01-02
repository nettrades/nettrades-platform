# =============================================================================
# FILE: deploy/training/everyday.py
# PURPOSE:
#   Questions about everything and nothing, so that a model doesn't forget what it
#   knew while it learns something new (#945). Who learns one thing for an hour and
#   nothing else gets worse at the rest, and models do as well.
#
#   So the model answers these questions itself before it learns anything, and then
#   learns its own answers beside the new examples: "this is you, stay like that".
#   No data from elsewhere is needed, and nobody's licence holds for it. The way is
#   known from research (self-synthesized rehearsal, arXiv 2403.01244 and 2602.20162).
#
#   WHICH QUESTIONS. Many kinds of them in several languages, that need a short
#   answer: an answer that isn't complete is left out. Whether the answer is right
#   doesn't matter; it is about staying the same. They must not be the questions that
#   test whether something was lost (GENERAL in src/core/comparison.py and in
#   scripts/testing/training_use_cases.py): test_train_script.py checks that.
#
# SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
# Copyright (c) 2027 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
# =============================================================================
"""QUESTIONS that a model answers itself before it learns."""

QUESTIONS = [line.strip() for line in """
Hello! Who are you?
What can you help me with?
Thank you, that helped me a lot.
I don't understand. Can you say it in simpler words?
Name three European rivers.
What is the largest ocean?
Which continent is Egypt in?
What is the capital of Japan?
Why is the sky blue? One sentence, please.
What causes the tides?
How does a vaccine work, in two sentences?
What is photosynthesis? Keep it short.
At what temperature does water boil?
What is the difference between weather and climate?
Why do leaves turn red in autumn?
Name four animals that lay eggs.
What does a thermometer measure?
How far is the moon from the earth?
Who wrote Romeo and Juliet?
In which century did the French Revolution happen?
What was the Silk Road?
Who painted the Mona Lisa?
What is a haiku? Give one example.
What is 17 times 3?
What is a quarter of 200?
I buy 3 apples for 2 euros each and pay with 10 euros. How much do I get back?
Is 91 a prime number?
What is the area of a room of 4 by 5 metres?
How many minutes are in two and a half hours?
Which number comes next: 2, 4, 8, 16?
Write the numbers from 1 to 5 in words.
Translate into French: Good morning, how are you?
Translate into German: The train is late.
Translate into Spanish: I would like a glass of water.
Translate into English: Où est la gare ?
Translate into English: Das Wetter ist heute schön.
What does the word "generous" mean?
Give me a synonym for "happy".
What is the plural of "mouse"?
Correct this sentence: She go to school every day.
Make this more polite: Send me the file now.
Shorten this: At this point in time we are not able to give you an answer.
Write one sentence about the sea.
Write a short birthday greeting for a colleague.
Write a polite sentence to decline an invitation.
Write a subject line for an e-mail about a meeting that was moved to Friday.
Write a two-line poem about rain.
Tell me a short joke.
Give me three names for a cat.
Suggest a title for a book about a lighthouse.
What are three good habits before going to bed?
What can I cook with eggs and potatoes?
How do I make tea?
Give me three tips for a job interview.
What should I check before I buy a used bicycle?
How do I calm down when I am angry?
Which is healthier, water or lemonade?
What do I do when a fuse has blown?
How do I tell a friend that I can't come?
What is a good present for a child of six?
What does a doctor mean by "blood pressure"?
Should I see a doctor when I have had a fever for five days?
Is it dangerous to mix cleaning products?
What is inflation?
What is the difference between a loan and a grant?
What does "gross" mean on a payslip?
What is a contract?
What does a lawyer do?
What is a democracy, in one sentence?
What is a balance sheet?
What is the difference between an invoice and a receipt?
What makes a good meeting?
Name two advantages and two disadvantages of working from home.
Sort these words by the alphabet: pear, apple, cherry.
Which of these is not a colour: red, table, green?
Put this into a list: milk, bread and cheese.
Answer only with yes or no: Is a whale a fish?
Answer with one word: what is the season after winter?
Give me the answer as JSON with the keys "name" and "age": Tom is 30 years old.
Extract the date from this text: The delivery arrives on 3 May 2024 at noon.
Is this sentence positive or negative: The food was cold and the waiter was rude.
Summarise in one sentence: The shop opens at nine. It closes at six. On Sunday it is closed.
What is a variable in programming?
Write a line of Python that prints the numbers from 1 to 10.
What does this SQL do: SELECT count(*) FROM orders;
What does HTML stand for?
How do I undo something in most programs?
What is a strong password?
What is a computer virus?
What is the difference between RAM and a hard disk?
What is artificial intelligence, in two sentences?
Can you make mistakes?
What is today's date?
What happened in the news this morning?
Tell me the phone number of my neighbour.
Was ist die Hauptstadt von Italien?
Wie viele Stunden hat ein Tag?
Erkläre kurz, was ein Regenbogen ist.
Nenne drei Obstsorten.
Schreibe einen freundlichen Satz zum Abschied.
Was ist der Unterschied zwischen "das" und "dass"?
Quelle est la capitale de l'Espagne ?
Combien font 12 plus 30 ?
Explique en une phrase ce qu'est un volcan.
Écris une phrase pour remercier un collègue.
¿Cuál es la capital de Portugal?
¿Qué es un terremoto? Responde en una frase.
Escribe una frase amable para pedir ayuda.
Qual è la capitale della Grecia?
Spiega in una frase che cos'è un vulcano.
Wat is de hoofdstad van Nederland?
Qual é a capital do Brasil?
Jaka jest stolica Polski?
中国的首都是哪里？
请用一句话解释什么是彩虹。
日本で一番高い山は何ですか。
ما هي عاصمة المغرب؟
भारत की राजधानी क्या है?
Is it better to ask one clear question or five at once?
What would you ask me before you plan a trip for me?
Explain to a child why we brush our teeth.
Explain to an expert, in one sentence, what a hash function does.
What is another word for "expensive"?
Name a fruit that is yellow.
Who decides what a word means?
What do a bird and a plane have in common?
If all cats are animals and Mimi is a cat, what is Mimi?
Goodbye!
""".strip().splitlines()]
