# Pull requests from the GitHub mirror

hgtd-tools lives on [CERN GitLab](https://gitlab.cern.ch/anstein/hgtd-tools){target="_blank"}. Everything that is pushed there is copied to the public mirror on [GitHub](https://github.com/ATLAS-HGTD/hgtd-tools){target="_blank"}, so people without a CERN account can read the code, open issues and send pull requests.

**GitLab is the only place where anything gets merged.** The mirror only goes from GitLab to GitHub, and every update overwrites GitHub. A pull request merged on GitHub would therefore be lost with the next push to GitLab, and it would skip the CI that only runs on GitLab: the tests, the pre-commit job and the API tests.

A pull request from GitHub therefore takes this route:

1. The contributor opens the pull request on GitHub. The review discussion stays there, where the contributor can follow it.
2. A maintainer copies the pull request branch to GitLab and opens a merge request from it. CI runs there.
3. The merge request is merged on GitLab, **without squashing**.
4. The mirror brings the merged commits to GitHub, which then marks the pull request as merged.

## Commands, per pull request

### Once: add the mirror as a remote

In your clone of the GitLab repository:

```shell
git remote add github https://github.com/ATLAS-HGTD/hgtd-tools.git
```

Reading pull requests from the public mirror needs no GitHub account.

### Bring the pull request over

For pull request number `N` (the number in its GitHub URL):

```shell
N=123
git fetch github "pull/$N/head:github-pr-$N"
git push origin "github-pr-$N" \
  -o merge_request.create \
  -o merge_request.target=master \
  -o merge_request.title="GitHub PR #$N: <title of the pull request>" \
  -o merge_request.description="From https://github.com/ATLAS-HGTD/hgtd-tools/pull/$N" \
  -o merge_request.remove_source_branch
```

`git fetch` copies the pull request's commits, unchanged, into a local branch `github-pr-N`. The `-o` push options make GitLab open the merge request straight away; without them, `git push origin "github-pr-$N"` is enough and GitLab prints a link to open it.

Then leave a short comment on the GitHub pull request with the link to the merge request, so the contributor can follow CI.

The branch `github-pr-N` is a normal GitLab branch, so the mirror copies it to GitHub as well until it is deleted.

### When the contributor updates the pull request

After new commits on GitHub, fetch again and update the merge request:

```shell
git switch master                        # the branch you fetch into must not be checked out
git fetch github "+pull/$N/head:github-pr-$N"
git push --force-with-lease origin "github-pr-$N"
```

The `+` lets the fetch follow a pull request that was rebased or amended. CI runs again on the merge request.

### Small fixes by the maintainer

To fix something yourself, for example what the `pre-commit` job reports, commit on top of the branch and push it to GitLab:

```shell
git switch "github-pr-$N"
# ... edit, commit ...
git push origin "github-pr-$N"
```

These commits only reach the merge request, not the pull request on GitHub. If the contributor keeps working on the pull request, ask them to include your fix, or fetch theirs again and re-apply yours.

### Merge on GitLab, without squashing

Merge the merge request on GitLab once CI has passed. **Untick "Squash commits"**, which is preselected in this project:

- Without squashing, the contributor's commits reach `master` unchanged, with their name as the author. As soon as the mirror has pushed `master`, GitHub recognises the commits of the pull request and marks it as merged.
- A squashed merge replaces them with one new commit: GitHub cannot tell that the pull request was merged, and the author credit goes to the merge request, so to you. If you squash anyway, add a `Co-authored-by: Name <email>` line for the contributor to the commit message, and close the pull request by hand with a link to the commit.

The same applies if the branch has to be rebased before merging: the commits change, and the pull request has to be closed by hand.

## Cleaning up

```shell
git switch master
git branch -D "github-pr-$N"
```

The GitLab branch is deleted with the merge, thanks to `merge_request.remove_source_branch` (or the "Delete source branch" option of the merge request).

## Issues on GitHub

Issues opened on the mirror are answered there. If one leads to work on the code, open a GitLab issue that links to it, and mention the GitLab issue in the GitHub one.

!!! note "Why not sync both ways?"

    GitLab can also pull from GitHub, so that a pull request merged on GitHub would arrive on GitLab. We do not use it: two-way mirroring can conflict when both sides change at about the same time, and anything merged on GitHub would bypass the CI that only runs on GitLab.

*Last updated: {{ last_updated }}*
