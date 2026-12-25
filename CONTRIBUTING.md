# Contributing to NETTRADES

Thank you for your interest in improving the NETTRADES Platform. To maintain a secure, legally defensible, and ethically sound ecosystem for sovereign AI automation, all contributors are required to sign our Contributor License Agreement (CLA) before any code or documentation modifications can be merged into our branches.

## Our Contribution Workflow

1. **Review our Ethical Stance:** Ensure your pull request aligns perfectly with our [Ethical Use Statement](ETHICAL-STATEMENT.md).
2. **Accept the CLA:** When you open a Pull Request, our automated validation assistant (`@cla-assistant`) will prompt you to cryptographically authorize the [Contributor License Agreement](Contributor-License-Agreement.md).
3. **Disclosure of Tooling:** If you utilized generative AI workflows or agentic code generation systems to engineer your contribution, you must explicitly disclose this in your PR description following the guidelines in Section 6 of the CLA.

If any part of your contribution was created with the assistance of generative AI tools:
- You must review the output and are fully responsible for its accuracy, quality, and originality.
- You must disclose such use to the Project at the time of submission.
- You must ensure that the terms of any AI tools used do not prohibit or restrict the use of the tool's output in a way that is inconsistent with the CLA.

**All contributors must sign our CLA before their pull request can be merged.**

When you open your first pull request, the **CLA Assistant bot** will automatically comment with a link to sign the CLA. Click the link, read the agreement, fill in the fields, and click "I agree" to sign.

**What happens when you sign:**
1. The CLA Assistant bot records your GitHub username and timestamp.
2. You only need to sign once — future contributions are automatically approved.

3. The PR status check updates to green, allowing the PR to be merged.

**Corporate Contributors:** If you are contributing on behalf of your employer, please ensure you have the authority to bind your employer to the CLA. For a Corporate CLA, contact legal@nettrades.ai

## How to Contribute

### 1. Fork the Repository
Fork the repository on GitHub and clone it locally.

### 2. Set Up Your Development Environment
Follow the [Developer Getting Started Guide](docs/developer/getting-started.md).

### 3. Create a Branch
```bash
git checkout -b feature/your-feature-name
```

### 4. Make Your Changes
Follow the [Style Guide](docs/developer/style-guide.md).

### 5. Write Tests
Include unit or integration tests for your changes.

Run the Python tests as CI does: `python3 scripts/run-python-tests.py`. The top of that file says what it needs, and how to run one part of several.

### 6. Update Documentation
If your change affects user-facing functionality, update the relevant documentation.

### 7. Open a Pull Request
Describe your changes and link any related issues. The CLA Assistant bot will check if you have signed the CLA.

### 8. Code Review
A maintainer will review your PR and may request changes. Once approved, your PR will be merged.

---

## Code Review Process
1. PR submitted -> CI checks run.
2. CLA check runs — if not signed, bot prompts you to sign.
3. Maintainer reviews -> may request changes.
4. PR approved -> merged into `main`.

---

## Need Help?
- Open an issue on GitHub.
- Join our community Discord.
- Email us at dev@nettrades.ai

---

## No Warranty and Limitation of Liability

1. **No Warranty:** YOUR CONTRIBUTIONS ARE PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE, TITLE, AND NON-INFRINGEMENT.
2. **Limitation of Liability:** IN NO EVENT SHALL NETTRADES, ITS AFFILIATES, ITS SUBSIDIARIES, OR ITS AUTHORIZED LICENSEES BE LIABLE TO YOU OR ANY THIRD PARTY FOR ANY CLAIM, DIRECT DAMAGES, INDIRECT DAMAGES, SPECIAL DAMAGES, INCIDENTAL DAMAGES, OR CONSEQUENTIAL DAMAGES ARISING FROM YOUR CONTRIBUTION, THE USE OF THE SOFTWARE PLATFORM, OR THE INTERACTION OF YOUR CODE WITH THE BASE WORK, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGES.

---

Thank you for contributing to the NETTRADES Platform!
