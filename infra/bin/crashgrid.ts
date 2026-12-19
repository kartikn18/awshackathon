import { App } from 'aws-cdk-lib';
import { CrashGridStack } from '../lib/crashgrid-stack';

new CrashGridStack(new App(), 'CrashGrid');
