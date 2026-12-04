from contextgraph.drift.remediation_prompt import build_remediation_prompt


def test_prompt_limits_changes_and_references_and_prioritizes_requirements():
    def fact(index, predicate):
        return {"subject": {"value": "urn:record:" + str(index)}, "predicate": {"value": predicate},
                "object": {"value": f"value {index}"}, "n3": f"statement {index}"}

    facts = [fact(0, "https://example.test/sourceHash"), *(fact(i, "returnType") for i in range(1, 11))]
    findings = [{"statement": item, "evidence": [{"source": f"file:///Source{i}.java", "location": "line 3"}]}
                for i, item in enumerate(facts)]
    patch = {"agent_id": "B", "patch_id": "urn:test-patch", "added_facts": facts, "evidence": {"findings": findings},
             "invalidated_assumptions": [{"assumption": "PaymentResult is current", "reason": "changed contract"}]}
    prompt = build_remediation_prompt(patch, action="RE-BRIEF")
    assert "value 1" in prompt and "value 8" in prompt
    assert "sourceHash" not in prompt and "value 9" not in prompt
    assert "3 more changes" in prompt and "3 more source references" in prompt
    assert "Source5.java" in prompt and "Source6.java" not in prompt
    assert "PaymentResult is current" in prompt
    assert build_remediation_prompt(patch, action="RE-BRIEF", deferred=True) is None
    assert build_remediation_prompt(patch, action="CONTINUE") is None
    assert build_remediation_prompt(None, action="RE-PLAN") is None


def test_prompt_handles_missing_source_location():
    patch = {"agent_id": "B", "evidence": {"findings": [{"evidence": [{"source": "file:///Payment.java"}]}]}}
    prompt = build_remediation_prompt(patch, action="RE-PLAN")
    assert "No fact changes were recorded" in prompt
    assert '"file:///Payment.java" (location not recorded)' in prompt
