import { ChatMessage, FileUpload, Agent, EngagementObjective } from './models';
import { SeaweedFS } from './seaweedfs';
import { ChatService } from './chatService';

class RedCell {
    private chatService: ChatService;
    private seaweedFS: SeaweedFS;
    private agent: Agent;

    constructor(chatService: ChatService, seaweedFS: SeaweedFS, agent: Agent) {
        this.chatService = chatService;
        this.seaweedFS = seaweedFS;
        this.agent = agent;
    }

    public async sendMessage(content: string, files: FileUpload[] = []): Promise<void> {
        const message = new ChatMessage(content, files);
        await this.chatService.sendMessage(message);
        await this.handleFileUploads(files);
    }

    private async handleFileUploads(files: FileUpload[]): Promise<void> {
        for (const file of files) {
            const fileId = await this.seaweedFS.uploadFile(file);
            this.chatService.linkFileToMessage(fileId, file);
        }
    }

    public async redirectAgent(newObjective: string, priority: boolean = false): Promise<void> {
        if (priority) {
            this.agent.interruptCurrentTask();
        }
        await this.agent.setObjective(newObjective);
        this.chatService.sendMessage(`Agent redirected to: ${newObjective}`);
    }

    public async startEngagement(objective: EngagementObjective): Promise<void> {
        switch (objective.type) {
            case 'security_research':
                await this.agent.startResearch(objective.details);
                break;
            case 'vulnerability_research':
                await this.agent.findVulnerabilities(objective.details);
                break;
            case 'ctf':
                await this.agent.solveCTF(objective.details);
                break;
            case 'bug_bounty':
                await this.agent.findBugBountyVulnerabilities(objective.details);
                break;
            case 'internet_scale_recon':
                await this.agent.performRecon(objective.details);
                break;
            case 'threat_intelligence':
                await this.agent.researchThreatIntelligence(objective.details);
                break;
            default:
                throw new Error('Unsupported engagement type');
        }
        this.chatService.sendMessage(`Engagement started: ${objective.type}`);
    }
}

export default RedCell;