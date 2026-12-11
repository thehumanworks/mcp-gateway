/-!
# The gateway's published names are unique

`mount_all` in `src/mcp_gateway/main.py` mounts each upstream server `s` with
FastMCP's namespace transform, which publishes

* tool or prompt `t` as `s ++ "_" ++ t`, and
* resource `scheme://path` as `scheme ++ "://" ++ s ++ "/" ++ path`, where
  `scheme` is the text before the first `:` (FastMCP's `^([^:]+://)(.*?)$`).

When two upstreams publish the same name, FastMCP keeps one and hides the other.
This file proves:

* `collision`: without a restriction on server names, two different
  (server, tool) pairs can publish the same name;
* `published_names_unique`: when server names satisfy `validName` (what
  `check_server_names` enforces), a published tool or prompt
  name determines the server and the original name;
* `resource_uris_unique`: likewise for resources with a `scheme://` URI.
  FastMCP leaves other URIs as they are, so those are not covered.

Names are lists of characters; a Lean `String` is a wrapper around one. The
tests in `tests/test_namespacing.py` check the links to the Python code that a
proof cannot: FastMCP really publishes these forms, and the Python regex accepts
exactly `validName`.
-/

namespace Namespacing

/-- The characters `check_server_names` allows in a server name. -/
def allowed (c : Char) : Bool :=
  c.isLower || c.isDigit || c == '-'

/-- A server name that `check_server_names` accepts, `(?!xn--)[a-z][a-z0-9-]*`:
it starts with a lowercase letter, uses only allowed characters and does not
start with `xn--`. Only the middle condition matters for uniqueness; the others
keep the name unchanged where it becomes a URL host, which the tests check. -/
def validName (s : List Char) : Prop :=
  (∃ c cs, s = c :: cs ∧ c.isLower = true) ∧ (∀ c ∈ s, allowed c = true) ∧ ¬ ['x', 'n', '-', '-'] <+: s

/-- Split at the first `sep`, as Python's `name.split(sep, 1)` does. -/
def splitFirst (sep : Char) : List Char → Option (List Char × List Char)
  | [] => none
  | c :: cs => if c = sep then some ([], cs) else (splitFirst sep cs).map fun (a, b) => (c :: a, b)

/-- Without a restriction on server names, server `a` with tool `b_c` and
server `a_b` with tool `c` both publish `a_b_c`. -/
theorem collision :
    ∃ s₁ t₁ s₂ t₂ : List Char, (s₁, t₁) ≠ (s₂, t₂) ∧ s₁ ++ '_' :: t₁ = s₂ ++ '_' :: t₂ :=
  ⟨['a'], ['b', '_', 'c'], ['a', '_', 'b'], ['c'], by decide, by decide⟩

/-- Splitting at the first `sep` recovers the pair when `sep` is not in `s`. -/
theorem splitFirst_join (sep : Char) (s t : List Char) (hs : sep ∉ s) :
    splitFirst sep (s ++ sep :: t) = some (s, t) := by
  induction s with
  | nil => simp [splitFirst]
  | cons c cs ih =>
    have hc : c ≠ sep := by
      intro h
      exact hs (by simp [h])
    have hcs : sep ∉ cs := by
      intro h
      exact hs (by simp [h])
    simp [splitFirst, hc, ih hcs]

/-- Joining with a separator that does not occur in the left part is injective. -/
theorem join_injective (sep : Char) (s₁ t₁ s₂ t₂ : List Char) (h₁ : sep ∉ s₁) (h₂ : sep ∉ s₂)
    (h : s₁ ++ sep :: t₁ = s₂ ++ sep :: t₂) : s₁ = s₂ ∧ t₁ = t₂ := by
  have e := splitFirst_join sep s₁ t₁ h₁
  rw [h, splitFirst_join sep s₂ t₂ h₂] at e
  simp at e
  exact ⟨e.1.symm, e.2.symm⟩

/-- A valid server name contains no character that `allowed` rejects, such as
the separators `_` and `/`. -/
theorem validName_excludes (s : List Char) (hs : validName s) (c : Char) (hc : allowed c = false) :
    c ∉ s := by
  intro hm
  have h := hs.2.1 c hm
  rw [hc] at h
  exact Bool.false_ne_true h

/-- Tools and prompts: for server names `check_server_names` accepts, two
published names are equal only for the same name on the same server. -/
theorem published_names_unique (s₁ t₁ s₂ t₂ : List Char) (h₁ : validName s₁) (h₂ : validName s₂)
    (h : s₁ ++ '_' :: t₁ = s₂ ++ '_' :: t₂) : s₁ = s₂ ∧ t₁ = t₂ :=
  join_injective '_' s₁ t₁ s₂ t₂ (validName_excludes s₁ h₁ '_' (by decide))
    (validName_excludes s₂ h₂ '_' (by decide)) h

/-- Resources with a `scheme://path` URI (no `:` in `scheme`): two published
URIs are equal only for the same URI on the same server. -/
theorem resource_uris_unique (sch₁ s₁ p₁ sch₂ s₂ p₂ : List Char) (c₁ : ':' ∉ sch₁) (c₂ : ':' ∉ sch₂)
    (h₁ : validName s₁) (h₂ : validName s₂)
    (h : sch₁ ++ ':' :: '/' :: '/' :: (s₁ ++ '/' :: p₁) = sch₂ ++ ':' :: '/' :: '/' :: (s₂ ++ '/' :: p₂)) :
    sch₁ = sch₂ ∧ s₁ = s₂ ∧ p₁ = p₂ := by
  obtain ⟨hsch, hrest⟩ := join_injective ':' _ _ _ _ c₁ c₂ h
  simp only [List.cons.injEq, true_and] at hrest
  obtain ⟨hs, hp⟩ := join_injective '/' _ _ _ _ (validName_excludes s₁ h₁ '/' (by decide))
    (validName_excludes s₂ h₂ '/' (by decide)) hrest
  exact ⟨hsch, hs, hp⟩

end Namespacing
