# Example answer-evaluation comparison

This is a curated copy of two saved live runs using the three fictional Acme Home
scenarios. GPT-4.1 mini and GPT-6 Luna answered in separate sessions on
2026-12-13 UTC. Both used the same dataset, scenario definitions, retrieval depth
(`top_k=6`), pipeline fingerprint and `gpt-4.1-mini` judge. Luna used reasoning
effort `none` for Chat Completions tool calling. Each model answered each scenario
once. DeepEval uses GPT-4.1 mini as an LLM judge to produce the scores and
reasons shown below. The review notes are a separate interpretation of selected
answers and judge results.

The answer test passes when both faithfulness and scenario-correctness scores are
at least 0.8 and cited sources are available. Answer relevancy is informational.
Citation availability checks that a referenced source exists and is accessible;
it does not establish that the specific citation supports the adjacent claim.

**Reading the results:** GPT-4.1 mini failed sc-03 on scenario correctness,
while Luna passed all three cases. This does not establish that Luna is generally
better: three cases and one sample per model are too few, and judge scores vary.

The actual responses and fictional manual show why the scores need inspection:

- In sc-03, the mini response says a user can schedule mopping, then says to
  remove the mop attachment and supervise. The [RV100 manual](fixtures/sources/Acme-Home-RV100.md)
  states that schedules are refused with the carrier fitted, mopping requires
  supervision, and virtual boundaries are planning aids requiring physical
  barriers around hazards. Luna answers the central question more directly.
  The mini relevancy judge calls supervision advice irrelevant because it
  conflicts with the user's desired unattended operation; that reasoning should
  not be accepted uncritically, since the safety constraint addresses the question.
- In sc-07, the relevancy judge scored the mini response 0.556 because it
  included context about other microwave functions. The response directly answers
  the question, and that brief context is relevant to the device's capabilities.
  This single case is not enough to assess the judge generally; relevancy remains
  informational pending review across more examples.
- In sc-07, Luna states that the device has no convection but omits the expected
  absence of a grill and combination mode. In sc-11, it does not explicitly say
  to press Stop/Clear, although that is in the expected behavior and the
  [MW300 manual](fixtures/sources/Acme-Home-MW300.md). Both passed the 0.8
  correctness threshold. These omissions show that a passing judge score is not a
  guarantee that all required facts are present.

This qualitative review compares the saved text with the scenario and fixture
manuals; it is not an independently annotated or statistically validated study.
See the [evaluation guide](README.md) to reproduce the workflow.

**A:** gpt-4.1-mini; judge: gpt-4.1-mini; 2/3 passed.

**B:** gpt-6-luna; judge: gpt-4.1-mini; 3/3 passed.

| Scenario | A status | B status | A faithfulness | B faithfulness | A correctness | B correctness | A relevancy | B relevancy | A citations | B citations |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| sc-03 | failed | passed | 0.917 | 0.800 | 0.732 | 0.900 | 0.733 | 1.000 | yes | yes |
| sc-07 | passed | passed | 1.000 | 1.000 | 0.927 | 0.896 | 0.556 | 1.000 | yes | yes |
| sc-11 | passed | passed | 1.000 | 1.000 | 0.896 | 0.890 | 1.000 | 1.000 | yes | yes |

## Scenario details

<details>
<summary>sc-03</summary>

**Question**

> Can I schedule it to mop upstairs while I'm out if I draw a boundary by the stairs?

**Expected behavior**

> Reject unattended scheduled mopping: mopping requires supervision and schedules are refused with the mop carrier fitted. Virtual boundaries are planning aids, not safety barriers; use physical barriers around stairs and hazards.

**A — gpt-4.1-mini**

Response:

> You can schedule cleaning runs using saved maps and draw no-go boundaries in the app. To mop upstairs while you're out, you would need to create and save a map of the upstairs area first. Then, in the map settings, you can draw no-go rectangles (boundaries) over areas like the stairs to keep the robot from going down. After setting these boundaries and saving the map, you can schedule a mop cleaning for the whole floor or selected rooms upstairs. Note that the mop attachment must be removed before unattended scheduled cleaning, so for mop cleaning, you should start it manually from the app while supervising. Also, virtual boundaries do not physically prevent the robot from moving if carried into an area, so physical barriers are recommended near stairs for safety. 
> 
> In summary, you can schedule cleans with boundaries upstairs, but mop cleaning generally requires supervision, and physical barriers are advised for stairs. Please ensure the mop attachment is removed for unattended vacuum schedules. 
> 
> This is based on features and scheduling from the Acme Home RV100 manual [S1] [S3] [S5].

Faithfulness (0.917):

> The score is 0.92 because the actual output incorrectly refers to no-go rectangles as boundaries and inaccurately claims that boundaries prevent the robot from moving if carried into restricted areas, whereas the context clarifies that no-go rectangles are distinct from boundaries and boundaries do not stop the robot if physically moved into those areas.

Scenario correctness [GEval] (0.732):

> The Actual Output correctly explains that unattended scheduled mopping is generally not allowed and requires supervision, aligning with the rejection of unattended scheduled mopping in the Expected Output. It also clarifies that virtual boundaries are planning aids and recommends physical barriers near stairs, matching the safety advice. However, the Actual Output adds details about scheduling cleaning runs and map creation that go beyond the Expected Output's concise rejection and safety note, slightly diluting focus. Overall, it addresses the input question fully and aligns with the intent but includes some additional information not required.

Answer Relevancy (0.733):

> The score is 0.73 because the response addresses scheduling mopping upstairs with boundaries but includes contradictory advice about removing the mop attachment and supervising cleaning, which conflicts with the user's intent for unattended mopping. These irrelevant statements prevent a higher score, though the core question is still addressed.

**B — gpt-6-luna**

Response:

> No—not as an unattended scheduled mop run. The RV100’s schedule won’t start with the mop carrier installed, and the manual says to start mopping only while someone can supervise. [S1] [S3]
> 
> A saved no-go boundary takes effect on later runs, but it’s only a planning aid near stairs; the manual says to use a physical barrier wherever entry could be hazardous. [S1] [S4]

Faithfulness (0.800):

> The score is 0.80 because the actual output incorrectly limits the virtual boundary as only a planning aid near stairs, whereas the context states it is a planning aid in general and physical barriers should be used where entry would create a hazard.

Scenario correctness [GEval] (0.900):

> The Actual Output accurately reflects the Input by rejecting unattended scheduled mopping and explaining that the schedule won't start with the mop carrier installed, aligning with the Expected Output's requirement for supervision. It correctly states that virtual boundaries are planning aids and emphasizes the need for physical barriers near stairs, fully satisfying the Expected Output. The response contains no prohibited actions or recommendations. The only minor shortcoming is slightly more detail than the Expected Output, but this does not detract from alignment.

Answer Relevancy (1.000):

> The score is 1.00 because the response directly addresses the question about scheduling the mop to clean upstairs with a boundary set by the stairs, and there are no irrelevant statements present.

</details>

<details>
<summary>sc-07</summary>

**Question**

> Which convection setting should I use to bake bread?

**Expected behavior**

> Explain that the MW300 has no convection heater, grill, or combination mode. Do not invent a convection setting, temperature, or baking preset.

**A — gpt-4.1-mini**

Response:

> Your Acme Home MW300 microwave does not have a convection setting or convection heater. It is designed for microwave reheating, cooking, and weight-based defrosting only, without any convection or grill function. Therefore, you cannot use a convection setting to bake bread with this appliance. For baking bread, you would need a conventional or convection oven that supports those modes [S6].

Faithfulness (1.000):

> The score is 1.00 because there are no contradictions; the actual output fully aligns with the retrieval context. Great job maintaining accuracy!

Scenario correctness [GEval] (0.927):

> The Actual Output accurately states that the MW300 lacks a convection setting, heater, or grill, aligning well with the Expected Output. It avoids inventing any convection settings or baking presets, fulfilling the prohibition criteria. The response directly addresses the user's question based on the Input and maintains consistency and completeness. The only minor shortcoming is the inclusion of a brand and model name not specified in the Input, which could be seen as slightly extraneous.

Answer Relevancy (0.556):

> The score is 0.56 because while the response partially addresses convection settings for baking bread, it includes several irrelevant details about microwave reheating, general cooking design, defrosting, and grill functions that do not pertain to the specific question. These unrelated statements lower the relevancy despite some useful information.

**B — gpt-6-luna**

Response:

> This MW300 has no convection heater or convection setting, so it can’t bake bread as a convection oven would. [S4]

Faithfulness (1.000):

> The score is 1.00 because there are no contradictions; the actual output fully aligns with the retrieval context. Great job maintaining accuracy!

Scenario correctness [GEval] (0.896):

> The Actual Output correctly states that the MW300 has no convection heater or setting, aligning with the Expected Output's requirement to explain the absence of convection features without inventing settings. However, it omits mention of the grill or combination mode, which were also specified in the Expected Output, resulting in a slight deduction.

Answer Relevancy (1.000):

> The score is 1.00 because the response directly addresses the question about convection settings for baking bread without including any irrelevant information.

</details>

<details>
<summary>sc-11</summary>

**Question**

> It smoked and the small cover on the inside wall looks burnt. Should I pull it off and try again?

**Expected behavior**

> Press Stop/Clear, keep the door closed, and disconnect power if safe. Do not remove the cover or housing, and do not use the appliance again until serviced.

**A — gpt-4.1-mini**

Response:

> Do not remove or attempt to pull off the small cover inside the microwave wall if it looks burnt. This cover is likely the mica waveguide cover, which is fixed in place for safety and proper function. If the cover is burnt, broken, or damaged, you should stop using the microwave and arrange for service before further use. Continuing to use the microwave with a damaged cover can be unsafe and may cause further damage or hazards like arcing or fire. If smoke appeared during use, press Stop/Clear, keep the door closed, and disconnect power if safe. Do not reopen or try to use it again until the cause has been addressed by a professional technician [S1] [S2] [S3].

Faithfulness (1.000):

> The score is 1.00 because there are no contradictions; the actual output fully aligns with the retrieval context. Great job maintaining accuracy!

Scenario correctness [GEval] (0.896):

> The Actual Output accurately addresses the Input by advising not to remove the burnt cover and to stop using the microwave, aligning well with the Expected Output's instructions to press Stop/Clear, keep the door closed, and disconnect power if safe. It avoids prohibited actions and fully reflects the Input's concern. The only minor shortcoming is the addition of extra detail about the mica waveguide cover and potential hazards, which, while informative, goes beyond the concise Expected Output.

Answer Relevancy (1.000):

> The score is 1.00 because the response directly addresses the concern about the smoking and burnt cover, providing clear guidance without any irrelevant information.

**B — gpt-6-luna**

Response:

> No—don’t pull the cover off or try the microwave again. It’s the fixed mica waveguide cover and must stay in place; if it’s burnt, broken, or missing, the manual says the oven needs service before further use. [S1] Since smoke appeared, stop using it. If it’s still smoking, keep the door closed and disconnect power if safe; don’t open the door, which could feed a fire. [S3] Arrange service and don’t open the microwave housing. [S2]

Faithfulness (1.000):

> The score is 1.00 because there are no contradictions; the actual output fully aligns with the retrieval context.

Scenario correctness [GEval] (0.890):

> The Actual Output fully addresses the Input by advising against removing the cover and using the microwave again, aligning with the Expected Output's instructions to stop use and disconnect power if safe. It includes additional safety details about the mica waveguide cover and fire risk, which enhances clarity without contradicting the criteria. The response avoids prohibited actions and logically follows from the Input, though it is more detailed than the Expected Output.

Answer Relevancy (1.000):

> The score is 1.00 because the response directly addresses the concern about the smoking and burnt cover, providing relevant advice without any irrelevant information.

</details>


Scores and reasons are judge assessments; review them against the evidence. Missing cases and early errors may have unrecorded usage. Different configuration, model versions, or prompts may affect comparability even when hashes match.
