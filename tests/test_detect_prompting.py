"""Prompt phrases -> detector caption -> project classes."""

from visiofirm.services.preannotate.prompting import prompting


def test_phrases_split_both_ways_and_map_to_classes():
    classes = ["circle", "square", "hard hat"]
    for prompt in ("red circle . blue square", "red circle, blue square", "red circle. blue square"):
        plan = prompting(classes, prompt=prompt)
        assert plan.prompts == ["red circle", "blue square"]
        assert plan.label_of("red circle") == "circle" and plan.label_of("blue square") == "square"
    plan = prompting(classes, prompt="person wearing a hard hat . dog")
    assert plan.label_of("person wearing a hard hat") == "hard hat"
    assert plan.label_of("dog") == "dog"  # no class named: the phrase is kept
    assert plan.label_of("wearing a hard") == "hard hat"  # a fragment of the phrase
    assert (
        prompting(classes, prompt="worker", prompt_map={"hard hat": "worker"}).label_of("worker")
        == "hard hat"
    )


def test_class_prompts_and_prompt_map():
    plan = prompting(["car", "van"], only=["van"], prompt_map={"van": "white delivery van"})
    assert plan.prompts == ["white delivery van"] and plan.label_of("white delivery van") == "van"
