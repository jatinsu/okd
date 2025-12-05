#!/usr/bin/env python3

"""
Issue Triage Workflow Test Script

This script helps create test issues for workflow testing.
Requires: GitHub CLI (gh) installed and authenticated.
"""

import subprocess
import sys
import time
import re
import json
from typing import List, Optional, Tuple
import unittest

# Colors for terminal output
GREEN = "\033[0;32m"
YELLOW = "\033[1;33m"
RED = "\033[0;31m"
NC = "\033[0m"

# Constants
WORKFLOW_WAIT_SECONDS = 10

# Compiled regex patterns for performance
_ISSUE_NUMBER_PATTERN = re.compile(r"/issues/(\d+)")
_ISSUE_NUMBER_IN_TITLE_PATTERN = re.compile(
    r"#\s*(\d+)\b"
)  # For "AI Triage for Issue #123"
_GITHUB_URL_PATTERN = re.compile(r"https://github\.com/[^\s]+")
_REPO_PATTERN = re.compile(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$")


# Utility functions
def extract_repo_from_git_url(git_url: str) -> Optional[str]:
    """Extract owner/repo from git URL."""
    if not git_url:
        return None
    match = _REPO_PATTERN.search(git_url.strip())
    return match.group(1) if match else None


def extract_issue_number_from_url(url: str) -> Optional[str]:
    """Extract issue number from GitHub issue URL."""
    match = _ISSUE_NUMBER_PATTERN.search(url)
    return match.group(1) if match else None


def extract_url_from_output(output: str) -> Optional[str]:
    """Extract GitHub URL from command output."""
    match = _GITHUB_URL_PATTERN.search(output)
    return match.group(0) if match else None


def print_colored(message: str, color: str = NC) -> None:
    """Print colored message to terminal."""
    print(f"{color}{message}{NC}")


# GitHub CLI functions
def run_command(cmd: List[str]) -> Tuple[int, str, str]:
    """Run a shell command and return exit code, stdout, stderr."""
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
        return result.returncode, result.stdout, result.stderr
    except FileNotFoundError as e:
        return 1, "", str(e)


def check_gh_cli() -> bool:
    """Check if GitHub CLI is installed."""
    exit_code, _, _ = run_command(["gh", "--version"])
    return exit_code == 0


def check_gh_auth() -> bool:
    """Check if GitHub CLI is authenticated."""
    exit_code, _, _ = run_command(["gh", "auth", "status"])
    return exit_code == 0


def get_repository() -> Optional[str]:
    """Get repository name from git remote or gh CLI."""
    # Try git remote
    exit_code, stdout, _ = run_command(["git", "remote", "get-url", "origin"])
    if exit_code == 0 and stdout:
        repo = extract_repo_from_git_url(stdout)
        if repo:
            return repo

    # Try gh CLI
    exit_code, stdout, _ = run_command(
        ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"]
    )
    if exit_code == 0 and stdout:
        return stdout.strip()

    return None


def get_issue_labels(repo: str, issue_number: str) -> List[str]:
    """Get current labels for an issue."""
    issue = get_issue(repo, issue_number)
    if not issue:
        return []
    return [label.get("name") for label in issue.get("labels", [])]


def create_test_issue(
    repo: str, title: str, body: str, labels: List[str], scenario: str
) -> Optional[str]:
    """Create a test issue and return the issue URL."""
    print_colored(f"Creating test issue: {scenario}", YELLOW)
    print(f"Title: {title}")
    print(f"Labels: {', '.join(labels)}\n")

    # Build command
    cmd = ["gh", "issue", "create", "--repo", repo, "--title", title, "--body", body]
    for label in labels:
        cmd.extend(["--label", label])

    # Create issue
    exit_code, stdout, stderr = run_command(cmd)
    if exit_code != 0:
        print_colored(f"✗ Failed to create issue: {stderr}", RED)
        return None

    # Extract URL and issue number (gh CLI outputs URL to stdout, fallback to stderr)
    issue_url = extract_url_from_output(stdout)
    if not issue_url:
        issue_url = extract_url_from_output(stderr)
    if not issue_url:
        print_colored("✗ Failed to extract issue URL", RED)
        return None

    issue_number = extract_issue_number_from_url(issue_url)
    print_colored(f"✓ Issue created: {issue_url}", GREEN)

    # Verify parameters (non-blocking, just for logging)
    if issue_number:
        print_colored("Verifying issue parameters...", YELLOW)
        if not verify_issue(repo, issue_number, title, body, labels):
            print_colored("⚠ Issue verification failed, but continuing", YELLOW)
        print()

    print(f"Waiting {WORKFLOW_WAIT_SECONDS} seconds for workflow to trigger...")
    time.sleep(WORKFLOW_WAIT_SECONDS)
    print()
    return issue_url


def get_issue(repo: str, issue_number: str):
    exit_code, stdout, stderr = run_command(
        [
            "gh",
            "issue",
            "view",
            issue_number,
            "--repo",
            repo,
            "--json",
            "title,body,labels",
        ]
    )

    if exit_code != 0:
        print_colored(f"✗ Failed to get issue #{issue_number}: {stderr}", RED)
        return {}

    try:
        # gh CLI outputs JSON to stdout, errors to stderr
        return json.loads(stdout) if stdout else {}
    except json.JSONDecodeError as e:
        print_colored(f"✗ Failed to parse issue #{issue_number}: {e}", RED)
        return {}


def get_issue_comments(repo: str, issue_number: str) -> List[dict]:
    """Get all comments for an issue."""
    exit_code, stdout, stderr = run_command(
        [
            "gh",
            "api",
            f"repos/{repo}/issues/{issue_number}/comments",
            "--jq",
            ".[] | {body: .body}",
        ]
    )

    if exit_code != 0:
        print_colored(
            f"⚠ Warning: Failed to fetch comments for issue #{issue_number}: {stderr}",
            YELLOW,
        )
        return []

    try:
        # gh CLI with --jq outputs one JSON object per line
        comments = []
        if stdout.strip():
            for line in stdout.strip().split("\n"):
                if line.strip():
                    try:
                        comment_data = json.loads(line)
                        # Extract just the body for our validation
                        comments.append({"body": comment_data.get("body", "")})
                    except json.JSONDecodeError:
                        # Skip malformed lines
                        continue
        return comments
    except json.JSONDecodeError as e:
        print_colored(
            f"⚠ Warning: Failed to parse comments for issue #{issue_number}: {e}",
            YELLOW,
        )
        return []


def get_workflow_runs(repo: str, workflow_name: str = "Triage New Issue") -> List[dict]:
    exit_code, stdout, stderr = run_command(
        [
            "gh",
            "run",
            "list",
            "--repo",
            repo,
            "--workflow",
            workflow_name,
            "--event",
            "issues",
            "--json",
            "databaseId,displayTitle,status,conclusion,createdAt,updatedAt",
            "--limit",
            "20",
        ]
    )
    if exit_code != 0:
        print_colored(f"⚠ Warning: Failed to query workflow runs: {stderr}", YELLOW)
        return []

    try:
        # gh CLI outputs JSON to stdout, errors to stderr
        return json.loads(stdout) if stdout else []
    except json.JSONDecodeError as e:
        print_colored(f"✗ Failed to parse workflow runs: {e}", RED)
        return []


class TestWorkflow(unittest.TestCase):
    """Test the issue triage workflow."""

    repo = None  # Class variable to store repository name

    @classmethod
    def setUpClass(cls):
        # Check prerequisites
        if not check_gh_cli():
            print_colored("Error: GitHub CLI (gh) is not installed.", RED)
            print("Install it from: https://cli.github.com/")
            sys.exit(1)

        print_colored("GitHub CLI detected\n", GREEN)

        if not check_gh_auth():
            print_colored("Error: Not authenticated with GitHub CLI.", RED)
            print("Run: gh auth login")
            sys.exit(1)

        print_colored("GitHub CLI authenticated\n", GREEN)

        repo = get_repository()
        if not repo:
            print_colored("Error: Could not determine repository.", RED)
            print("Please run from a git repository or ensure gh CLI is configured.")
            sys.exit(1)

        cls.repo = repo  # Store repo as class variable
        print_colored(f"Repository: {cls.repo}\n", GREEN)

    def test_workflow(self):
        """Test the issue triage workflow."""
        repo = type(self).repo  # Access class variable directly
        test_scenarios = get_test_scenarios()
        created_issues = []
        scenario_metadata = {}  # Map issue_number -> scenario metadata
        
        for test in test_scenarios:
            issue_url = create_test_issue(
                repo=repo,
                title=test["title"],
                body=test["body"],
                labels=test["labels"],
                scenario=test["scenario"],
            )
            if issue_url:
                created_issues.append(issue_url)
                issue_number = extract_issue_number_from_url(issue_url)
                if issue_number:
                    # Store scenario metadata for validation
                    scenario_metadata[issue_number] = {
                        "is_positive": test.get("is_positive", False),
                        "expected_assessment": test.get("expected_assessment"),
                        "expected_labels": test.get("expected_labels", test["labels"]),
                        "scenario": test["scenario"],
                    }

        # Summary
        print_colored("\n=== Test Issues Created ===\n", GREEN)
        print(
            f"Created {len(created_issues)} out of {len(test_scenarios)} test issues\n"
        )

        self.validate_test_issues(repo, created_issues, scenario_metadata)

        print("Next steps:")
        print(f"1. Go to: https://github.com/{repo}/issues")
        print("2. Check the Actions tab to see workflow runs")
        print("3. Review each test issue for AI assessment comments\n")
        print("To view workflow runs:")
        print(f"  gh run list --repo {repo} --workflow='Triage New Issue'\n")

    def validate_test_issues(
        self, repo: str, created_issues: List[str], scenario_metadata: dict
    ) -> None:
        """Validate workflow completion for all created issues."""
        # Extract issue numbers
        issue_numbers = []
        for issue in created_issues:
            issue_number = extract_issue_number_from_url(issue)
            if issue_number:
                issue_numbers.append(issue_number)

        # Validate each issue with retry logic
        for issue_number in issue_numbers:
            metadata = scenario_metadata.get(issue_number, {})
            self._validate_issue_with_retry(repo, issue_number, metadata)

    def _validate_issue_with_retry(
        self, repo: str, issue_number: str, metadata: dict
    ) -> None:
        """Validate a single issue with exponential backoff retries."""
        max_retries = 3
        base_wait_seconds = 10
        scenario = metadata.get("scenario", "Unknown")

        for attempt in range(max_retries + 1):
            # Fetch current workflow runs
            runs = get_workflow_runs(repo)

            # Build lookup map for this issue
            # Find the most recent run for this issue (runs are already sorted by most recent first)
            run = None
            for workflow_run in runs:
                title = workflow_run.get("displayTitle", "")
                match = _ISSUE_NUMBER_IN_TITLE_PATTERN.search(title)
                if match:
                    issue_num = match.group(1)
                    # Use exact string match to avoid partial matches (e.g., #1 matching #11)
                    if issue_num == issue_number:
                        run = workflow_run
                        break  # Take the first (most recent) match

            if not run:
                if attempt < max_retries:
                    wait_time = base_wait_seconds * (2 ** attempt)
                    print_colored(
                        f"⚠ No workflow run found for issue #{issue_number} ({scenario}), waiting {wait_time}s before retry {attempt + 1}/{max_retries}...",
                        YELLOW,
                    )
                    time.sleep(wait_time)
                    continue
                else:
                    print_colored(
                        f"⚠ No workflow run found for issue #{issue_number} ({scenario})", YELLOW
                    )
                    self.fail(f"Issue {issue_number} ({scenario}): No workflow run found")
                    return

            # Extract status
            status = run.get("status", "unknown")
            conclusion = run.get("conclusion", "unknown")
            run_id = run.get("databaseId")
            created = run.get("createdAt", "")
            updated = run.get("updatedAt", "")

            # Validate required fields
            if not run_id:
                self.fail(f"Issue {issue_number} ({scenario}): No run_id found")
                return
            if not created:
                self.fail(f"Issue {issue_number} ({scenario}): No createdAt timestamp")
                return
            if not updated:
                self.fail(f"Issue {issue_number} ({scenario}): No updatedAt timestamp")
                return

            # If status is in_progress and we haven't exhausted retries, wait and retry
            if status == "in_progress" and attempt < max_retries:
                wait_time = base_wait_seconds * (2 ** attempt)
                print_colored(
                    f"Issue #{issue_number} ({scenario}) → Status: {status}, Conclusion: {conclusion}",
                    YELLOW,
                )
                print_colored(
                    f"⏳ Workflow still in progress, waiting {wait_time}s before retry {attempt + 1}/{max_retries}...",
                    YELLOW,
                )
                time.sleep(wait_time)
                continue

            # Status is either completed or we've exhausted retries
            print_colored(
                f"Issue #{issue_number} ({scenario}) → Status: {status}, Conclusion: {conclusion}",
                (
                    GREEN
                    if conclusion == "success"
                    else YELLOW if status == "completed" else RED
                ),
            )

            # Validate status and conclusion
            if status == "in_progress":
                self.fail(
                    f"Issue {issue_number} ({scenario}) did not complete after {max_retries} retries with exponential backoff"
                )
                return

            self.assertEqual(
                status,
                "completed",
                f"Issue {issue_number} ({scenario}) did not complete",
            )
            self.assertEqual(
                conclusion,
                "success",
                f"Issue {issue_number} ({scenario}) did not complete successfully",
            )
            print_colored(f"✓ Issue {issue_number} ({scenario}) workflow validated", GREEN)

            # Validate labels if expected
            expected_labels = metadata.get("expected_labels")
            if expected_labels:
                self._validate_issue_labels(repo, issue_number, expected_labels, scenario)

            # Validate AI assessment comment if this scenario should have one
            if metadata.get("is_positive") or metadata.get("expected_assessment"):
                expected_assessment = metadata.get("expected_assessment")
                self._validate_ai_assessment_comment(repo, issue_number, expected_assessment, scenario)

            return

    def _validate_issue_labels(
        self, repo: str, issue_number: str, expected_labels: List[str], scenario: str
    ) -> None:
        """Validate that issue has the expected labels after workflow runs."""
        time.sleep(2)  # Allow labels to propagate
        
        actual_labels = get_issue_labels(repo, issue_number)
        expected_labels_set = set(expected_labels)
        actual_labels_set = set(actual_labels)
        
        # Check if kind/bug label is preserved (should be if it was in original labels)
        if "kind/bug" in expected_labels_set:
            if "kind/bug" not in actual_labels_set:
                self.fail(
                    f"Issue {issue_number} ({scenario}): Expected 'kind/bug' label to be preserved, but it's missing. "
                    f"Actual labels: {sorted(actual_labels)}"
                )
            else:
                print_colored(
                    f"✓ Issue {issue_number} ({scenario}): 'kind/bug' label preserved",
                    GREEN,
                )
        
        # Check AI assessment labels (e.g., ai:bug-triage:critical-coreapi)
        # We're lenient: require ai:bug-triage prefix and component match, but severity can differ
        ai_labels = [label for label in expected_labels_set if label.startswith("ai:")]
        if ai_labels:
            for expected_ai_label in ai_labels:
                # Extract component from expected label (format: ai:bug-triage:severity-component)
                # e.g., "ai:bug-triage:critical-installation" -> "installation"
                if not expected_ai_label.startswith("ai:bug-triage:"):
                    # If it doesn't match expected format, do exact match
                    if expected_ai_label not in actual_labels_set:
                        self.fail(
                            f"Issue {issue_number} ({scenario}): Expected AI label '{expected_ai_label}' not found. "
                            f"Actual labels: {sorted(actual_labels)}"
                        )
                    else:
                        print_colored(
                            f"✓ Issue {issue_number} ({scenario}): AI label '{expected_ai_label}' correctly assigned",
                            GREEN,
                        )
                    continue
                
                # Extract component from expected label
                # Format: ai:bug-triage:severity-component
                parts = expected_ai_label.replace("ai:bug-triage:", "").split("-", 1)
                if len(parts) < 2:
                    # Fallback to exact match if format is unexpected
                    if expected_ai_label not in actual_labels_set:
                        self.fail(
                            f"Issue {issue_number} ({scenario}): Expected AI label '{expected_ai_label}' not found. "
                            f"Actual labels: {sorted(actual_labels)}"
                        )
                    continue
                
                expected_component = parts[1]  # e.g., "installation", "coreapi", "networking"
                
                # Check if any actual label has ai:bug-triage prefix and contains the component
                found_match = False
                matching_label = None
                for actual_label in actual_labels:
                    if actual_label.startswith("ai:bug-triage:"):
                        # Extract component from actual label
                        actual_parts = actual_label.replace("ai:bug-triage:", "").split("-", 1)
                        if len(actual_parts) >= 2 and actual_parts[1] == expected_component:
                            found_match = True
                            matching_label = actual_label
                            break
                
                if not found_match:
                    self.fail(
                        f"Issue {issue_number} ({scenario}): Expected AI label with component '{expected_component}' not found. "
                        f"Expected format: ai:bug-triage:*{expected_component}. "
                        f"Actual labels: {sorted(actual_labels)}"
                    )
                else:
                    print_colored(
                        f"✓ Issue {issue_number} ({scenario}): AI label '{matching_label}' found (component '{expected_component}' matches)",
                        GREEN,
                    )

    def _validate_ai_assessment_comment(
        self, repo: str, issue_number: str, expected_assessment: Optional[str] = None, scenario: str = "Unknown"
    ) -> None:
        """Validate that AI assessment comment is present with expected severity-component format."""
        # Add a small delay to allow comments to propagate through GitHub API
        time.sleep(2)
        
        # Retry fetching comments with exponential backoff
        max_comment_retries = 3
        base_wait_seconds = 3
        
        for attempt in range(max_comment_retries + 1):
            comments = get_issue_comments(repo, issue_number)
            
            # Debug: Log what comments we found
            if comments:
                print_colored(
                    f"  Found {len(comments)} comment(s) for issue #{issue_number} ({scenario})",
                    YELLOW,
                )
                # Show first 150 chars of each comment for debugging
                for i, comment in enumerate(comments):
                    body_preview = comment.get("body", "")[:150].replace("\n", " ")
                    print_colored(
                        f"  Comment {i+1}: {body_preview}...",
                        YELLOW,
                    )
            
            # Search for the AI assessment text in comments
            assessment_found = False
            found_assessment = None
            for comment in comments:
                body = comment.get("body", "")
                if "AI Assessment:" in body:
                    # Extract the severity-component format (e.g., "critical-CoreAPI" or "high-Networking")
                    match = re.search(r"AI Assessment:\s*([^\n\s]+)", body, re.IGNORECASE)
                    if match:
                        found_assessment = match.group(1).strip()
                        # AI assessment comment found - validate format (severity-component)
                        if re.match(r"^(critical|high|medium|low)-(coreapi|networking|installation|storage|webconsole|documentation)$", found_assessment, re.IGNORECASE):
                            assessment_found = True
                            print_colored(
                                f"✓ Issue {issue_number} ({scenario}): Found AI Assessment comment with '{found_assessment}'",
                                GREEN,
                            )
                            return
            
            # If not found and we have retries left, wait and retry
            if not assessment_found and attempt < max_comment_retries:
                wait_time = base_wait_seconds * (2 ** attempt)
                print_colored(
                    f"⏳ AI Assessment comment not found yet for issue #{issue_number} ({scenario}), waiting {wait_time}s before retry {attempt + 1}/{max_comment_retries}...",
                    YELLOW,
                )
                time.sleep(wait_time)
                continue
            
            # If we've exhausted retries, fail the test with detailed error
            if not assessment_found:
                if not comments:
                    self.fail(
                        f"Issue {issue_number} ({scenario}): No comments found (expected AI Assessment comment after {max_comment_retries + 1} attempts)"
                    )
                else:
                    # Check what assessment was actually provided
                    actual_assessments = []
                    for comment in comments:
                        body = comment.get("body", "")
                        if "AI Assessment:" in body:
                            match = re.search(r"AI Assessment:\s*([^\n\s]+)", body, re.IGNORECASE)
                            if match:
                                actual_assessments.append(match.group(1).strip())
                    
                    if actual_assessments:
                        self.fail(
                            f"Issue {issue_number} ({scenario}): AI Assessment comment found but format is invalid. "
                            f"Expected format: severity-component (e.g., critical-CoreAPI). "
                            f"Found: {', '.join(actual_assessments)}"
                        )
                    else:
                        self.fail(
                            f"Issue {issue_number} ({scenario}): AI Assessment comment not found in issue comments after {max_comment_retries + 1} attempts"
                        )
                return


def verify_issue(
    repo: str,
    issue_number: str,
    expected_title: str,
    expected_body: str,
    expected_labels: List[str],
) -> bool:
    """Verify that the created issue has the expected parameters."""

    try:
        issue = get_issue(repo, issue_number)
        if not issue:
            return False

        issues_found = []

        # Verify title
        if issue.get("title") != expected_title:
            print_colored("⚠ Warning: Title mismatch", YELLOW)
            print(f"  Expected: {expected_title}")
            print(f"  Actual: {issue.get('title')}")
            issues_found.append("title")

        # Verify body (normalize whitespace)
        if issue.get("body", "").rstrip() != expected_body.rstrip():
            print_colored("⚠ Warning: Body mismatch", YELLOW)
            issues_found.append("body")

        # Verify labels
        actual_labels = {label.get("name") for label in issue.get("labels", [])}
        expected_labels_set = set(expected_labels)

        if actual_labels != expected_labels_set:
            print_colored("⚠ Warning: Labels mismatch", YELLOW)
            print(f"  Expected: {sorted(expected_labels)}")
            print(f"  Actual: {sorted(actual_labels)}")
            missing = expected_labels_set - actual_labels
            extra = actual_labels - expected_labels_set
            if missing:
                print(f"  Missing: {sorted(missing)}")
            if extra:
                print(f"  Extra: {sorted(extra)}")
            issues_found.append("labels")

        if issues_found:
            print_colored(f"⚠ Verification issues: {', '.join(issues_found)}", YELLOW)
            return False

        print_colored("✓ All parameters verified", GREEN)
        return True

    except json.JSONDecodeError:
        print_colored("⚠ Warning: Failed to parse verification response", YELLOW)
        return False


def get_test_scenarios() -> List[dict]:
    """Return list of test scenarios with realistic Kubernetes/OpenShift contexts."""
    tests = [
        {
            "title": "[TEST] Scenario 1: Complete Cluster API Failure",
            "body": """**Describe the bug**
All control plane nodes became unresponsive, causing complete cluster outage. API server stops responding to all requests.

**Version**
OKD 4.15.0-0.okd-2024-03-15-123456

**Steps to Reproduce**
1. Deploy OKD 4.15 cluster on bare metal with 3 control plane nodes
2. After 48 hours of uptime, API server stops responding
3. Verify: oc get nodes returns timeout errors
4. Check API server logs show etcd connection failures

**Expected behavior**
Cluster should remain available and API server should respond to all requests

**Actual behavior**
All API requests fail with connection timeout. Cluster is completely inaccessible. etcd quorum may be lost.

**Environment**
- Platform: Bare metal
- OKD version: 4.15.0-0.okd-2024-03-15-123456
- Number of control plane nodes: 3
- Network: OVN-Kubernetes
- etcd: 3 member cluster

**Logs/Error Messages**
```
E0315 14:30:00.123456 apiserver.go:1234] Unable to connect to etcd: dial tcp 10.0.1.5:2379: connect: connection refused
E0315 14:30:05.123456 cache.go:567] Failed to list *v1.Node: the server is currently unable to handle the request
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 1: Complete Cluster API Failure - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:critical-coreapi"],
        },
        {
            "title": "[TEST] Scenario 2: OpenShift IPI Installation",
            "body": """**Describe the bug**
Cluster installation fails during bootstrap phase when using custom VPC configuration on AWS.

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567
IPI installation method on AWS

**How reproducible**
100% - happens every time with custom VPC

**Expected behavior**
Installation should complete successfully

**Actual behavior**
Bootstrap times out after 30 minutes""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 2: OpenShift IPI Installation Missing Details",
            "is_positive": True,
            "expected_assessment": "Missing Details",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-installation"],
        },
        {
            "title": "[TEST] Scenario 3: Networking CNI Issue",
            "body": """**Describe the bug**
Pods can't reach each other across nodes. But sometimes they can reach each other. The error messages say it's a network policy issue but the logs show DNS problems. I tried restarting the network pods and that fixed it once, but then it broke again the next day. Maybe it's related to the firewall rules? Or could it be a CNI plugin bug?""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 3: Networking CNI Issue Needs Clarification",
            "is_positive": True,
            "expected_assessment": "Needs Clarification",
            "expected_labels": ["kind/bug", "ai:bug-triage:medium-networking"],
        },
        {
            "title": "[TEST] Scenario 4: Storage PV Mounting Issue",
            "body": """**Describe the bug**
Persistent volumes fail to mount on worker nodes after upgrading cluster from OKD 4.15 to 4.16.

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567

**Steps to Reproduce**
1. Upgrade cluster from OKD 4.15 to 4.16 using standard upgrade procedure
2. Create PVC with storage class 'gp3-csi' on AWS
3. Deploy pod with volumeMount referencing the PVC
4. Observe pod status: oc get pods -w

**Expected behavior**
PV should mount successfully and pod should start normally

**Actual behavior**
Pod remains in Pending state indefinitely. Events show: "Unable to attach or mount volumes: timed out waiting for the condition"

**Environment**
- Platform: AWS
- OKD version: 4.16.0-0.okd-2024-06-10-234567
- Storage class: gp3-csi
- CSI driver: ebs-csi-driver-operator
- Previous version: 4.15.0-0.okd-2024-03-15-123456

**Logs/Error Messages**
```
E0610 08:15:00.123456 mount_linux.go:175] Mount failed: exit status 32
Mounting command: systemd-run
Mounting arguments: --description=Kubernetes transient mount for /var/lib/kubelet/pods/...
E0610 08:15:05.123456 attacher.go:123] Failed to attach volume: volume not found
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 4: Storage PV Mounting Issue - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-storage"],
        },
        {
            "title": "[TEST] Scenario 5: Incomplete Bug Report",
            "body": "My cluster doesn't work. Help!",
            "labels": ["kind/bug"],
            "scenario": "Scenario 5: Incomplete Bug Report - Missing Details",
            "is_positive": True,
            "expected_assessment": "Missing Details",
            "expected_labels": ["kind/bug", "ai:bug-triage:medium-coreapi"],
        },
        {
            "title": "[TEST] Scenario 6: Ingress Controller CrashLoop",
            "body": """**Describe the bug**
Ingress controller pods enter CrashLoopBackOff state after cluster upgrade, causing all routes to be inaccessible.

**Version**
OKD 4.17.0-0.okd-2024-09-01-345678

**Steps to Reproduce**
1. Upgrade OKD cluster from 4.16 to 4.17
2. Wait for ingress controller pods to restart
3. Check pod status: oc get pods -n openshift-ingress
4. Observe CrashLoopBackOff state

**Expected behavior**
Ingress controller pods should run normally and routes should be accessible

**Actual behavior**
All ingress controller pods crash repeatedly. Routes return 503 Service Unavailable. External traffic cannot reach applications.

**Environment**
- Platform: AWS
- OKD version: 4.17.0-0.okd-2024-09-01-345678
- Ingress controller: haproxy-router
- Number of replicas: 2

**Logs/Error Messages**
```
E0901 12:00:00.123456 router.go:456] Failed to initialize router: failed to load certificates: x509: certificate has expired or is not yet valid
F0901 12:00:01.123456 router.go:234] Router initialization failed, exiting
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 6: Ingress Controller CrashLoop - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-networking"],
        },
        {
            "title": "[TEST] Scenario 7: WebConsole UI Issue",
            "body": """**Describe the bug**
Button text in WebConsole is misaligned on mobile viewport, causing poor user experience.

**Version**
OKD 4.17.0-0.okd-2024-09-01-345678

**Steps to Reproduce**
1. Open WebConsole on mobile device (or resize browser to mobile width)
2. Navigate to Projects page
3. Observe "Create Project" button text alignment

**Expected behavior**
Button text should be centered and properly aligned

**Actual behavior**
Text is shifted to the right by approximately 5 pixels, making it difficult to read

**Environment**
- Platform: Any
- Browser: Chrome Mobile 120, Safari Mobile 17
- OKD version: 4.17.0-0.okd-2024-09-01-345678
- Screen size: 375x667 (iPhone SE)""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 7: WebConsole UI Issue - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:low-webconsole"],
        },
        {
            "title": "[TEST] Scenario 8: Operator Subscription Stuck",
            "body": """**Describe the bug**
The Elasticsearch Operator fails to install from the OperatorHub. The subscription remains in an "UpgradePending" state indefinitely, citing dependency resolution failures.

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567

**Steps to Reproduce**
1. Navigate to Operators > OperatorHub
2. Select "OpenShift Elasticsearch Operator"
3. Click Install (stable channel)
4. Check Installed Operators view

**Expected behavior**
Operator installs successfully and status becomes "Succeeded".

**Actual behavior**
Operator status hangs at "UpgradePending".

**Logs/Error Messages**
```
Status: ResolutionFailed
Message: constraints not satisfiable: no operators found in package elasticsearch-operator-v5.8 in the catalog referencing image registry.redhat.io/openshift4/ose-elasticsearch-operator
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 8: Operator Subscription Stuck - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:medium-operator"],
        },
        {
            "title": "[TEST] Scenario 9: Node Degraded Config Mismatch",
            "body": """**Describe the bug**
Worker node 'worker-2' has entered a Degraded state. The Machine Config Daemon (MCD) reports a verification failure when attempting to apply the latest configuration, causing drift between the desired and current state.

**Version**
OKD 4.15.0-0.okd-2024-03-15-123456

**Steps to Reproduce**
1. Apply a new MachineConfig object to the worker pool
2. Wait for MCO to apply changes
3. Run `oc get nodes` and `oc get mcp`

**Expected behavior**
MachineConfigPool updates successfully and nodes return to Ready state.

**Actual behavior**
Worker-2 status is Ready,SchedulingDisabled,Degraded. MCP shows degraded machine count 1.

**Logs/Error Messages**
```
Node worker-2 is reporting: "Machine Config Daemon is degraded: verify failure: file /etc/containers/registries.conf content mismatch"
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 9: Node Degraded Config Mismatch - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-machineconfig"],
        },
        {
            "title": "[TEST] Scenario 10: Java App OOM CrashLoop",
            "body": """**Describe the bug**
The sample backend application constantly restarts with a CrashLoopBackOff status immediately after deployment. It appears the default limits are insufficient for the Java heap requirements.

**Version**
OKD 4.17.0-0.okd-2024-09-01-345678

**Steps to Reproduce**
1. Deploy the 'example-java-app' using the provided Helm chart
2. Watch pod status in the topology view

**Expected behavior**
Pod enters Running state.

**Actual behavior**
Pod status cycles: ContainerCreating -> Running -> OOMKilled -> CrashLoopBackOff.

**Logs/Error Messages**
```
[0.003s][warning][os,container] The processor count 1 is less than the active processor count 2.
Terminating due to java.lang.OutOfMemoryError: Java heap space
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 10: Java App OOM CrashLoop - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:low-workload"],
        },
        {
            "title": "[TEST] Scenario 11: RBAC Forbidden Error for Logs",
            "body": """**Describe the bug**
Users assigned the 'view' cluster role are unable to stream logs from pods in their project. They receive a 403 Forbidden error despite having read access to the namespace.

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567

**Steps to Reproduce**
1. Create a user 'dev-user'
2. Bind 'view' role to 'dev-user' in project 'test-namespace'
3. Login as 'dev-user'
4. Attempt `oc logs deployment/frontend`

**Expected behavior**
Logs stream to the console.

**Actual behavior**
Request is denied.

**Logs/Error Messages**
```
Error from server (Forbidden): pods "frontend-7d45f-abcde" is forbidden: User "dev-user" cannot get resource "pods/log" in API group "" in the namespace "test-namespace"
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 11: RBAC Forbidden Error - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-auth"],
        },
        {
            "title": "[TEST] Scenario 12: KubeVirt CDI Import Timeout",
            "body": """**Describe the bug**
The Containerized Data Importer (CDI) fails to import a Fedora 35 QCOW2 image into a DataVolume. The importer pod hangs at 0% progress and eventually times out.

**Version**
OKD 4.15 with OpenShift Virtualization Operator 4.15

**Steps to Reproduce**
1. Create a DataVolume manifest pointing to an external HTTP source
2. Apply the manifest
3. Check PVC status

**Expected behavior**
DataVolume transitions from ImportScheduled -> Importing -> Succeeded.

**Actual behavior**
DataVolume stays in ImportInProgress state for 1 hour then fails.

**Logs/Error Messages**
```
importer-pod logs:
I0610 10:00:00.123 context.go:100] connect to [http://mirror.example.com/fedora.qcow2](http://mirror.example.com/fedora.qcow2): dial tcp: i/o timeout
E0610 10:05:00.123 importer.go:50] Unable to stream data: Read error
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 12: KubeVirt CDI Import Timeout - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-kubevirt"],
        },
                {
            "title": "[TEST] Scenario 13: Bare Metal Provisioning Disk Wipe Fail",
            "body": """**Describe the bug**
Bare Metal Host provisioning fails during the disk cleaning stage. The ironic-python-agent reports that it cannot find the root device to wipe, even though inspection passed successfully.

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567

**Steps to Reproduce**
1. Create a BareMetalHost with correct BMC credentials
2. Set 'online: true' to trigger provisioning
3. Observe the provisioning logs

**Expected behavior**
Host provisions successfully and becomes Ready.

**Actual behavior**
Provisioning fails in the 'cleaning' phase.

**Logs/Error Messages**
```
deploy_utils.py:123] Failed to find disk to erase.
ironic.drivers.modules.agent_base: ProvisioningError: Clean step erase_devices_metadata failed on node 5d909: Root device not found.
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 13: Bare Metal Provisioning Disk Wipe Fail - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-ironic"],
        },
        {
            "title": "[TEST] Scenario 14: Etcd High Fsync Latency",
            "body": """**Describe the bug**
The cluster API is experiencing high latency and intermittent 504 errors. Prometheus alerts indicate that etcd disk fsync duration is consistently exceeding 500ms on all control plane nodes.

**Version**
OKD 4.17.0-0.okd-2024-09-01-345678

**Steps to Reproduce**
1. Run a heavy workload on the cluster (e.g., creating 500 pods)
2. Monitor etcd dashboard in Grafana
3. Check `etcd_disk_wal_fsync_duration_seconds` metric

**Expected behavior**
Etcd fsync duration should remain under 10ms for cluster stability.

**Actual behavior**
Fsync duration spikes to 800ms-1s. API server becomes unresponsive.

**Logs/Error Messages**
```
etcdserver: failed to send out heartbeat on time (exceeded the 100ms timeout)
etcdserver: slow fdatasync detected, took 1.20394s, threshold 500ms
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 14: Etcd High Fsync Latency - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:critical-controlplane"],
        },
        {
            "title": "[TEST] Scenario 15: CoreDNS Intermittent Lookup Failure",
            "body": """**Describe the bug**
Applications in the cluster are experiencing intermittent "Name or service not known" errors when trying to resolve external domains. Internal service discovery works fine.

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567

**Steps to Reproduce**
1. Log into a debug pod: `oc debug node/worker-1`
2. Run a loop of `curl -v https://google.com`
3. Observe sporadic failures

**Expected behavior**
External DNS resolution should be reliable.

**Actual behavior**
Approximately 1 in 10 requests fail with a DNS timeout.

**Logs/Error Messages**
```
[ERROR] plugin/errors: 2 google.com. A: read udp 10.128.0.15:43584->169.254.169.254:53: i/o timeout
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 15: CoreDNS Intermittent Lookup Failure - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:medium-network"],
        },
        {
            "title": "[TEST] Scenario 16: Bootstrap Ignition Config 404",
            "body": """**Describe the bug**
The bootstrap node fails to start the installer because it cannot fetch the ignition configuration from the cluster's internal endpoint. The bootstrap machine enters a reboot loop.

**Version**
OKD 4.15.0-0.okd-2024-03-15-123456 (IPI on AWS)

**Steps to Reproduce**
1. Run `openshift-install create cluster`
2. Monitor bootstrap logs via serial console

**Expected behavior**
Bootstrap node fetches ignition config and starts the control plane.

**Actual behavior**
Bootstrap fails to fetch config with HTTP 404.

**Logs/Error Messages**
```
GET [https://api-int.cluster.example.com:22623/config/master](https://api-int.cluster.example.com:22623/config/master)
HTTP/1.0 404 Not Found
Ignition: failed to fetch config: resource not found
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 16: Bootstrap Ignition Config 404 - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-installation"],
        },
        {
            "title": "[TEST] Scenario 17: VSphere CSI Volume Provisioning Error",
            "body": """**Describe the bug**
Dynamic volume provisioning fails on VSphere. The PVC remains in Pending state. The CSI driver complains that no datastores are found in the requested topology segment.

**Version**
OKD 4.17.0-0.okd-2024-09-01-345678

**Steps to Reproduce**
1. Create a StorageClass with `allowedTopologies` set to `region-a`
2. Create a PVC using this StorageClass
3. Observe PVC status

**Expected behavior**
PVC binds to a newly created PV.

**Actual behavior**
PVC remains Pending.

**Logs/Error Messages**
```
csi-provisioner: failed to provision volume: failed to get datastore: no datastores found in topology segment: [region=region-a, zone=zone-1]
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 17: VSphere CSI Volume Provisioning Error - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:medium-storage"],
        },
        {
            "title": "[TEST] Scenario 18: AWS API Throttling During Install",
            "body": """**Describe the bug**
Cluster installation on AWS fails during the infrastructure creation phase. The installer logs indicate severe API throttling errors when attempting to create Load Balancers and Security Groups.

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567

**Steps to Reproduce**
1. Run `openshift-install create cluster` with a high `replicas` count in `install-config.yaml`
2. Observe the installation logs

**Expected behavior**
Infrastructure creates successfully within standard timeouts.

**Actual behavior**
Installation fails with "RequestLimitExceeded".

**Logs/Error Messages**
```
level=error msg="error creating load balancer: Throttling: Rate exceeded"
level=error msg="status code: 400, request id: abc-123-def-456"
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 18: AWS API Throttling - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-install"],
        },
        {
            "title": "[TEST] Scenario 19: OAuth Login 500 Error",
            "body": """**Describe the bug**
After configuring an HTPasswd identity provider, users attempting to log in receive a generic "Internal Server Error" page. The OAuth server logs show permission issues accessing the secret containing the htpasswd file.

**Version**
OKD 4.17.0-0.okd-2024-09-01-345678

**Steps to Reproduce**
1. Apply `OAuth` configuration referencing a secret `htpasswd-secret`
2. Navigate to Console URL
3. Select HTPasswd IDP and attempt login

**Expected behavior**
User is redirected to the dashboard.

**Actual behavior**
Browser displays 500 Internal Server Error.

**Logs/Error Messages**
```
E0901 14:00:00.123 oauth-server.go:100] error resolving identity: open /var/config/user/htpasswd: permission denied
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 19: OAuth Login 500 Error - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-auth"],
        },
        {
            "title": "[TEST] Scenario 20: CVO Unable to Pull Release Image",
            "body": """**Describe the bug**
The Cluster Version Operator (CVO) is reporting 'Degraded'. It cannot pull the release image payload for the target update version, preventing any cluster updates or verify operations.

**Version**
OKD 4.15.0-0.okd-2024-03-15-123456

**Steps to Reproduce**
1. Initiate a cluster upgrade via `oc adm upgrade`
2. Check `oc get co cluster-version`

**Expected behavior**
CVO pulls the image and begins the update graph resolution.

**Actual behavior**
CVO enters Degraded state.

**Logs/Error Messages**
```
Cluster version is degraded: ImagePullBackOff: rpc error: code = Unknown desc = reading manifest sha256:abc... in quay.io/openshift/okd: toomanyrequests: You have reached your pull rate limit.
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 20: CVO Pull Rate Limit - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:critical-controlplane"],
        },
        {
            "title": "[TEST] Scenario 21: Cross-Node MTU Fragmentation",
            "body": """**Describe the bug**
Large TCP packets are being dropped between nodes, causing significant performance degradation for database replication. It appears the OVN-Kubernetes MTU setting does not match the underlying physical network MTU, leading to improper fragmentation.

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567

**Steps to Reproduce**
1. Deploy a pod on Node A and Node B
2. Run `ping -s 1500 <pod-ip>` from one to the other

**Expected behavior**
Packets should be fragmented or pass if MTU is correct.

**Actual behavior**
Packets are dropped; only small packets pass.

**Logs/Error Messages**
```
kernel: [1234.56] ovn-k8s-mp0: dropped over-mtu packet: 1514 > 1400
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 21: Cross-Node MTU Fragmentation - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:medium-network"],
        },
        {
            "title": "[TEST] Scenario 22: Community Operators Catalog Unhealthy",
            "body": """**Describe the bug**
The default 'community-operators' CatalogSource is in an unhealthy state. No community operators are visible in the OperatorHub UI. The catalog pod is crashing.

**Version**
OKD 4.17.0-0.okd-2024-09-01-345678

**Steps to Reproduce**
1. Check `oc get catalogsource -n openshift-marketplace`
2. Observe status of `community-operators`

**Expected behavior**
CatalogSource should be 'READY'.

**Actual behavior**
Status is 'TRANSIENT_FAILURE' or pod is CrashLoopBackOff.

**Logs/Error Messages**
```
grpc: addrConn.createTransport failed to connect to {10.129.2.5:50051 0  <nil>}: connect: connection refused
Last state: Terminated with Exit Code 137 (OOMKilled)
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 22: Community Operators Catalog Unhealthy - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:medium-operator"],
        },
        {
            "title": "[TEST] Scenario 23: Namespace Termination Stuck on Finalizer",
            "body": """**Describe the bug**
I deleted a project `test-demo`, but it has been stuck in 'Terminating' state for 3 days. It appears a custom resource from a deleted operator still has a finalizer that cannot be cleared.

**Version**
OKD 4.15.0-0.okd-2024-03-15-123456

**Steps to Reproduce**
1. `oc delete project test-demo`
2. Wait...
3. `oc get project test-demo`

**Expected behavior**
Project should disappear.

**Actual behavior**
Project remains in Terminating.

**Logs/Error Messages**
```
Namespace "test-demo" is being deleted.
Discovery failed for some groups, 1 resource(s) were not discovered.
Finalizer "[example.com/cleanup](https://example.com/cleanup)" is preventing deletion.
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 23: Namespace Termination Stuck - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:low-workload"],
        },
        {
            "title": "[TEST] Scenario 24: Ironic BMC Power Status Timeout",
            "body": """**Describe the bug**
Ironic is unable to verify the power status of a bare metal host. It can connect to the BMC via IPMI, but the power status command times out, causing the host to flip between "Available" and "Error".

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567

**Steps to Reproduce**
1. Register a BMC using ipmi driver
2. Watch `oc get bmh`

**Expected behavior**
Power status is reported correctly.

**Actual behavior**
Power status is "Unknown" or errors out.

**Logs/Error Messages**
```
ironic.drivers.modules.ipmitool: IPMI command failed: Power status for node 3a1b2c failed: recv failed: Connection timed out
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 24: Ironic BMC Power Status Timeout - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-ironic"],
        },
                {
            "title": "[TEST] Scenario 25: FIPS Installation Checksum Mismatch",
            "body": """**Describe the bug**
Installing OKD with FIPS mode enabled fails during the bootstrap phase. The installer reports a checksum mismatch for the FIPS-compliant cryptographic module.

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567 (FIPS enabled)

**Steps to Reproduce**
1. Set `fips: true` in `install-config.yaml`
2. Run `openshift-install create cluster`
3. Monitor bootstrap logs

**Expected behavior**
Cluster installs with FIPS mode active.

**Actual behavior**
Installation fails during disk image verification.

**Logs/Error Messages**
```
level=error msg="initramfs verification failed: checksum mismatch for /boot/fips-module"
level=fatal msg="failed to initialize FIPS mode"
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 25: FIPS Installation Checksum Mismatch - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-install"],
        },
        {
            "title": "[TEST] Scenario 26: CSI Volume Snapshot Timeout",
            "body": """**Describe the bug**
Taking a snapshot of a PersistentVolumeClaim backed by the AWS EBS CSI driver times out. The VolumeSnapshot object remains in `ReadyToUse: false` state.

**Version**
OKD 4.17.0-0.okd-2024-09-01-345678

**Steps to Reproduce**
1. Create a `VolumeSnapshot` resource referencing an existing PVC
2. Watch `oc get volumesnapshot`

**Expected behavior**
Snapshot becomes `ReadyToUse: true` within seconds.

**Actual behavior**
Snapshot hangs for 10+ minutes then errors.

**Logs/Error Messages**
```
Warning  SnapshotCreationError  2m  snapshot-controller  Failed to create snapshot: timed out waiting for external-snapshotter
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 26: CSI Volume Snapshot Timeout - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:medium-storage"],
        },
        {
            "title": "[TEST] Scenario 27: Egress IP Not Assigned",
            "body": """**Describe the bug**
I configured an EgressIP for a project namespace, but pods in that namespace are still using the node's IP for outbound traffic. The EgressIP object shows the IP as assigned, but tcpdump shows otherwise.

**Version**
OKD 4.15.0-0.okd-2024-03-15-123456

**Steps to Reproduce**
1. Assign EgressIP `10.0.128.50` to project `my-app`
2. Run `oc rsh` into a pod in `my-app`
3. `curl ifconfig.me`

**Expected behavior**
The returned IP should be `10.0.128.50`.

**Actual behavior**
The returned IP is the node's primary IP address.

**Logs/Error Messages**
```
ovnkube-node logs:
E0415 10:00:00.123 egress_ip.go:456] Failed to add egress IP rule: invalid argument
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 27: Egress IP Not Assigned - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:medium-network"],
        },
        {
            "title": "[TEST] Scenario 28: Etcd Defrag Loop",
            "body": """**Describe the bug**
The etcd operator is constantly running defragmentation on all members every 5 minutes, causing severe performance degradation and API timeouts. Database size is small (200MB).

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567

**Steps to Reproduce**
1. Monitor etcd operator logs
2. Check `etcd_disk_defrag_duration_seconds` metric

**Expected behavior**
Defrag should only run when fragmentation threshold is reached (usually larger db size).

**Actual behavior**
Defrag runs continuously in a loop.

**Logs/Error Messages**
```
I0610 12:00:00.123 defrag_controller.go:100] Starting defragmentation for member etcd-0
I0610 12:05:00.123 defrag_controller.go:100] Starting defragmentation for member etcd-0
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 28: Etcd Defrag Loop - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:critical-controlplane"],
        },
        {
            "title": "[TEST] Scenario 29: VM Live Migration Fail",
            "body": """**Describe the bug**
Attempting to live migrate a running VirtualMachineInstance (VMI) to another node fails. The VMI gets stuck in "Migrating" state and eventually the migration is cancelled.

**Version**
OKD 4.17 with OpenShift Virtualization 4.17

**Steps to Reproduce**
1. `virtctl migrate my-vm`
2. Watch `oc get vmi my-vm`

**Expected behavior**
VM migrates seamlessly to the target node.

**Actual behavior**
Migration hangs.

**Logs/Error Messages**
```
virt-handler:
E0901 15:00:00.123 migration.go:200] Migration failed: domain job info error: internal error: connection closed due to keepalive timeout
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 29: VM Live Migration Fail - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-kubevirt"],
        },
        {
            "title": "[TEST] Scenario 30: Registry Auth for Operator Catalog",
            "body": """**Describe the bug**
I created a custom CatalogSource pointing to a private registry. The CatalogSource pod fails with `ImagePullBackOff`. I have created the global pull secret, but OLM doesn't seem to be using it for the catalog pod.

**Version**
OKD 4.15.0-0.okd-2024-03-15-123456

**Steps to Reproduce**
1. Create CatalogSource pointing to `private.registry.com/my-catalog:latest`
2. Ensure pull secret exists in `openshift-config`
3. Check catalog pod status

**Expected behavior**
Catalog pod pulls image and starts.

**Actual behavior**
Pod fails to pull image: unauthorized.

**Logs/Error Messages**
```
Failed to pull image "[private.registry.com/my-catalog:latest](https://private.registry.com/my-catalog:latest)": rpc error: code = Unknown desc = Error response from daemon: Head "[https://private.registry.com/v2/my-catalog/manifests/latest](https://private.registry.com/v2/my-catalog/manifests/latest)": unauthorized: authentication required
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 30: Registry Auth for Operator Catalog - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:medium-operator"],
        },
        {
            "title": "[TEST] Scenario 31: Kubelet GC Failure",
            "body": """**Describe the bug**
Kubelet on worker nodes is failing to garbage collect unused images, leading to disk pressure and eventually `DiskPressure` node condition. The `image-gc-high-threshold` is set to 85%, but usage is at 95%.

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567

**Steps to Reproduce**
1. Fill node disk with images
2. Monitor `/var/lib/containers` usage
3. Check kubelet logs

**Expected behavior**
Kubelet triggers GC and removes unused images when threshold is crossed.

**Actual behavior**
GC does not run or fails to remove images.

**Logs/Error Messages**
```
E0610 16:00:00.123 image_gc_manager.go:300] failed to garbage collect required amount of images. Wanted to free 10GB, freed 0GB.
E0610 16:00:00.123 image_gc_manager.go:305] failed to remove image "sha256:abc...": container runtime error: resource busy
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 31: Kubelet GC Failure - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-machineconfig"],
        },
        {
            "title": "[TEST] Scenario 32: LoadBalancer Service Pending",
            "body": """**Describe the bug**
I created a Service of type `LoadBalancer` for my application, but it never gets an external IP assigned. It stays in Pending state indefinitely. I am running on AWS.

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567

**Steps to Reproduce**
1. `oc create service loadbalancer my-svc --tcp=80:8080`
2. `oc get svc -w`

**Expected behavior**
An External-IP is assigned from the cloud provider.

**Actual behavior**
External-IP remains `<pending>`.

**Logs/Error Messages**
```
Events:
  Type     Reason                  Age   From                Message
  Warning  SyncLoadBalancerFailed  5m    service-controller  Error syncing load balancer: failed to ensure load balancer: RequestLimitExceeded: Your quota allows for 20 addresses, but you have 20.
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 32: LoadBalancer Service Pending - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:medium-network"],
        },
        {
            "title": "[TEST] Scenario 33: Deployment Rollout Stuck (Quota)",
            "body": """**Describe the bug**
A deployment rollout is stuck. The new replica set cannot create pods because the namespace resource quota for CPU has been exceeded. The deployment status says "Progressing" but no new pods are starting.

**Version**
OKD 4.17.0-0.okd-2024-09-01-345678

**Steps to Reproduce**
1. Define a ResourceQuota hard limit for CPU in namespace
2. Trigger a deployment rollout that requires more CPU than available
3. Check `oc get deployment`

**Expected behavior**
Rollout should fail or warn clearly about quota.

**Actual behavior**
Deployment hangs in progressing state.

**Logs/Error Messages**
```
Message: "pods \"frontend-56c89c\" is forbidden: exceeded quota: compute-resources, requested: cpu=500m, used: cpu=1800m, limited: cpu=2"
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 33: Deployment Rollout Stuck (Quota) - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:low-workload"],
        },
        {
            "title": "[TEST] Scenario 34: Service Account Token Rotation Fail",
            "body": """**Describe the bug**
Pods are failing to authenticate to the API server after the cluster's signing key was rotated. It seems the Service Account tokens mounted in the pods were not updated or invalidated correctly, leading to 401 Unauthorized errors.

**Version**
OKD 4.15.0-0.okd-2024-03-15-123456

**Steps to Reproduce**
1. Wait for automatic BoundServiceAccountTokenVolume rotation (or trigger manually)
2. Check logs of long-running pods

**Expected behavior**
Kubelet updates the projected volume with the new token.

**Actual behavior**
Pod continues using old token and gets 401.

**Logs/Error Messages**
```
E0315 10:00:00.123 client.go:100] Unable to authenticate: Unauthorized
Reflector: failed to list *v1.Secret: Unauthorized
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 34: Service Account Token Rotation Fail - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-auth"],
        },
        {
            "title": "[TEST] Scenario 35: Ironic RAM Inspection Mismatch",
            "body": """**Describe the bug**
Hardware inspection for a new worker node fails validation. Ironic detects 64GB of RAM, but the `BareMetalHost` definition specifies 128GB. The node goes into an error state instead of updating the definition or alerting.

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567

**Steps to Reproduce**
1. Create BMH with `hardwareProfile: memory: 128GB`
2. Boot machine with actual 64GB RAM
3. Watch inspection phase

**Expected behavior**
Inspection completes, possibly flagging the mismatch.

**Actual behavior**
Node enters `enrollment error`.

**Logs/Error Messages**
```
Validation failed: hardware profile mismatch: memory (expected 128GB, found 64GB)
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 35: Ironic RAM Inspection Mismatch - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-ironic"],
        },
        {
            "title": "[TEST] Scenario 36: Installer DNS Validation Fail",
            "body": """**Describe the bug**
The `openshift-install` binary fails immediately during validation. It claims it cannot resolve the base domain, even though `dig` works perfectly fine from the same terminal.

**Version**
OKD 4.17.0-0.okd-2024-09-01-345678

**Steps to Reproduce**
1. `export KUBECONFIG=...`
2. `openshift-install create cluster --dir=./install`

**Expected behavior**
Installer proceeds to infrastructure creation.

**Actual behavior**
Fails with DNS validation error.

**Logs/Error Messages**
```
FATAL failed to initialize: failed to validate base domain: domain "example.com" is not resolvable: lookup example.com on 127.0.0.53:53: server misbehaving
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 36: Installer DNS Validation Fail - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-install"],
        },
        {
            "title": "[TEST] Scenario 37: Operator CSV Pending",
            "body": """**Describe the bug**
The ClusterServiceVersion (CSV) for the 'Web Terminal' operator is stuck in `Pending` phase. It lists a requirement for a specific API that supposedly doesn't exist, but `oc api-resources` shows it is there.

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567

**Steps to Reproduce**
1. Install Web Terminal Operator
2. Check `oc get csv`

**Expected behavior**
CSV transitions to `InstallReady` -> `Installing` -> `Succeeded`.

**Actual behavior**
CSV stuck in `Pending`.

**Logs/Error Messages**
```
Status: Pending
Message: requirement not met: minKubeVersion (1.29.0)
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 37: Operator CSV Pending - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:medium-operator"],
        },
        {
            "title": "[TEST] Scenario 38: Node PID Limit Exhaustion",
            "body": """**Describe the bug**
Worker node became NotReady. Logs show that the PIDs cgroup limit has been reached. A rogue pod spawned thousands of processes, causing the Kubelet to starve for resources and fail to report heartbeat.

**Version**
OKD 4.15.0-0.okd-2024-03-15-123456

**Steps to Reproduce**
1. Deploy a fork bomb container (controlled environment)
2. Watch node status

**Expected behavior**
Kubelet should evict the pod or enforce limits.

**Actual behavior**
Entire node becomes unresponsive.

**Logs/Error Messages**
```
cgroup: fork rejected by pids controller in /kubepods.slice
runtime: failed to create new OS thread (have 32000 already; errno=11)
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 38: Node PID Limit Exhaustion - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-machineconfig"],
        },
                {
            "title": "[TEST] Scenario 39: API Server Watch Cache OOM",
            "body": """**Describe the bug**
The API Server crashed with an OOMKilled error. The cluster has a large number of secrets and configmaps, and it appears the watch cache grew beyond the available memory limits of the control plane node.

**Version**
OKD 4.17.0-0.okd-2024-09-01-345678

**Steps to Reproduce**
1. Create 50k Secrets in various namespaces
2. Initiate a controller that watches all secrets
3. Monitor API server memory usage

**Expected behavior**
API Server should handle the load or reject connections, not crash.

**Actual behavior**
API Server pod is OOMKilled.

**Logs/Error Messages**
```
Termination Reason: OOMKilled
LastState: Terminated (exit code 137)
Log: W0901 12:00:00.123 watch_cache.go:200] watch cache size exceeded limit
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 39: API Server Watch Cache OOM - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:critical-coreapi"],
        },
        {
            "title": "[TEST] Scenario 40: PV Resize Filesystem Error",
            "body": """**Describe the bug**
I expanded a PVC from 10Gi to 20Gi. The underlying AWS EBS volume was resized, but the filesystem on the node remains at 10Gi. The `csi-resizer` logs indicate a failure to run `xfs_growfs`.

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567

**Steps to Reproduce**
1. Edit PVC, change storage request 10Gi -> 20Gi
2. Check `oc get pvc` status
3. Check `df -h` inside the pod

**Expected behavior**
Filesystem resizes to match the volume.

**Actual behavior**
PVC shows 'FileSystemResizePending' condition.

**Logs/Error Messages**
```
NodeExpandVolume.NodeExpandVolume failed for volume "pvc-1234": mount failed: exit status 1
xfs_growfs: /var/lib/kubelet/pods/.../mount: is not a mounted XFS filesystem
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 40: PV Resize Filesystem Error - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:medium-storage"],
        },
        {
            "title": "[TEST] Scenario 41: Multus Secondary Interface Missing",
            "body": """**Describe the bug**
Pods defined with a Multus secondary network annotation start successfully, but the secondary interface (`net1`) is missing inside the container. The `macvlan` CNI plugin logs are silent.

**Version**
OKD 4.15.0-0.okd-2024-03-15-123456

**Steps to Reproduce**
1. Create NetworkAttachmentDefinition `macvlan-conf`
2. Create Pod with annotation `k8s.v1.cni.cncf.io/networks: macvlan-conf`
3. `oc exec -it pod -- ip link`

**Expected behavior**
`net1` interface exists.

**Actual behavior**
Only `eth0` and `lo` are present.

**Logs/Error Messages**
```
No specific error in events, but multus logs show:
E0315 14:00:00.123 delegate.go:150] Delegate CNI plugin returned error: failed to find master interface: "ens3"
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 41: Multus Secondary Interface Missing - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-network"],
        },
        {
            "title": "[TEST] Scenario 42: VM Migration Network Policy Block",
            "body": """**Describe the bug**
Live migration of Virtual Machines fails between nodes. It appears the default `NetworkPolicy` on the `openshift-kubevirt` namespace is blocking the migration traffic on port 49152.

**Version**
OKD 4.17 with OpenShift Virtualization 4.17

**Steps to Reproduce**
1. Apply a 'default-deny' NetworkPolicy to the cluster
2. Attempt to migrate a running VM

**Expected behavior**
Migration succeeds (system namespaces should be whitelisted).

**Actual behavior**
Migration fails with connection timeout.

**Logs/Error Messages**
```
virt-handler: failed to connect to migration target 10.128.2.5:49152: connection timed out
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 42: VM Migration Network Policy Block - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:high-kubevirt"],
        },
        {
            "title": "[TEST] Scenario 43: CronJob Suspended Indefinitely",
            "body": """**Describe the bug**
A CronJob configured to run every minute (`* * * * *`) has stopped creating jobs. The `suspend` field is set to `false`, but the controller status reports `LastScheduleTime` was 3 days ago. No events explain why it stopped.

**Version**
OKD 4.16.0-0.okd-2024-06-10-234567

**Steps to Reproduce**
1. Create a CronJob
2. Wait for a few executions
3. Observe it stops creating jobs

**Expected behavior**
Jobs continue to spawn on schedule.

**Actual behavior**
No new jobs created.

**Logs/Error Messages**
```
ControllerManager:
I0610 10:00:00.123 cronjob_controllerv2.go:300] Job creation failed: pods "job-123" is forbidden: exceeded quota: object-count
```""",
            "labels": ["kind/bug"],
            "scenario": "Scenario 43: CronJob Suspended Indefinitely - Ready for Review",
            "is_positive": True,
            "expected_assessment": "Ready for Review",
            "expected_labels": ["kind/bug", "ai:bug-triage:low-workload"],
        },

    ]
    return tests

def main() -> None:
    """Main function to run tests."""
    # Run unittest test suite
    unittest.main(verbosity=2)


if __name__ == "__main__":
    main()
